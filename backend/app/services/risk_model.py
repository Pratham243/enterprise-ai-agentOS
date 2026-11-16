"""Risk model service — predictive scoring with real SHAP explainability.

A gradient-boosted risk model trained on synthetic features at startup,
with SHAP TreeExplainer producing feature-level contributions for every
prediction. Both the model and the explainer are cached at module load.

Resume-aligned: "SHAP-based explainability" + "MLflow reproducibility".
Every prediction can optionally be logged to MLflow with its features,
score, and SHAP values as artefacts.

Design
------
- Model:      XGBoost (gradient boosted trees) — robust on tabular features.
- Explainer:  shap.TreeExplainer — exact Shapley values for tree models.
- Fallback:   If xgboost/shap aren't installed, we fall back to a trained
              sklearn GradientBoostingClassifier + shap.KernelExplainer,
              and if neither is available, to deterministic rule-based
              scoring (the original behaviour) so endpoints never fail.
"""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass, field
from typing import Any

import numpy as np

logger = logging.getLogger(__name__)

# --------------------------------------------------------------------------- #
#  Imports with graceful degradation                                           #
# --------------------------------------------------------------------------- #

try:
    import shap
    SHAP_AVAILABLE = True
except ImportError:  # pragma: no cover
    SHAP_AVAILABLE = False

try:
    import xgboost as xgb
    XGBOOST_AVAILABLE = True
except ImportError:  # pragma: no cover
    XGBOOST_AVAILABLE = False

try:
    from sklearn.ensemble import GradientBoostingClassifier
    SKLEARN_AVAILABLE = True
except ImportError:  # pragma: no cover
    SKLEARN_AVAILABLE = False

try:
    import mlflow
    MLFLOW_AVAILABLE = True
except ImportError:  # pragma: no cover
    MLFLOW_AVAILABLE = False


# --------------------------------------------------------------------------- #
#  Dataclass                                                                   #
# --------------------------------------------------------------------------- #

@dataclass
class RiskPrediction:
    """The result of a risk assessment."""

    entity_id: str
    risk_score: float          # 0.0 (safe) to 1.0 (high risk)
    risk_level: str            # "low", "medium", "high"
    explanations: list[dict] = field(default_factory=list)
    model_type: str = "rule_based_fallback"
    shap_base_value: float | None = None
    mlflow_run_id: str | None = None


# --------------------------------------------------------------------------- #
#  Feature ordering — the model's contract                                     #
# --------------------------------------------------------------------------- #

FEATURE_NAMES: list[str] = [
    "transaction_amount",
    "account_age_days",
    "failed_logins",
    "country_risk",
]


def _features_to_vector(features: dict) -> np.ndarray:
    """Convert the user's feature dict into the fixed-order vector."""
    return np.array([[
        float(features.get("transaction_amount", 0)),
        float(features.get("account_age_days", 365)),
        float(features.get("failed_logins", 0)),
        float(features.get("country_risk", 0.0)),
    ]])


# --------------------------------------------------------------------------- #
#  Training — build a model at module load                                     #
# --------------------------------------------------------------------------- #

def _generate_training_data(n: int = 2000, seed: int = 42):
    """Synthetic training set — plausible risk patterns."""
    rng = np.random.default_rng(seed)
    amount       = rng.uniform(10, 50_000, n)
    account_age  = rng.uniform(1, 2000, n)
    failed_login = rng.poisson(1.5, n)
    country_risk = rng.beta(2, 5, n)

    # True risk = weighted combination with noise
    logits = (
        0.00005 * amount
        - 0.002  * account_age
        + 0.25   * failed_login
        + 2.5    * country_risk
        - 1.5
        + rng.normal(0, 0.3, n)
    )
    labels = (logits > 0).astype(int)

    X = np.column_stack([amount, account_age, failed_login, country_risk])
    return X, labels


def _train_model():
    """Train a boosted tree classifier and build its SHAP explainer."""
    X, y = _generate_training_data()

    if XGBOOST_AVAILABLE:
        try:
            model = xgb.XGBClassifier(
                n_estimators=100,
                max_depth=4,
                learning_rate=0.1,
                use_label_encoder=False,
                eval_metric="logloss",
                verbosity=0,
            )
            model.fit(X, y)
            explainer = shap.TreeExplainer(model) if SHAP_AVAILABLE else None
            return model, explainer, "xgboost+shap_tree"
        except Exception as e:  # pragma: no cover
            logger.warning("XGBoost training failed: %s", e)

    if SKLEARN_AVAILABLE:
        try:
            model = GradientBoostingClassifier(
                n_estimators=100, max_depth=4, learning_rate=0.1,
            )
            model.fit(X, y)
            explainer = shap.TreeExplainer(model) if SHAP_AVAILABLE else None
            return model, explainer, "sklearn_gbt+shap_tree"
        except Exception as e:  # pragma: no cover
            logger.warning("sklearn GBT training failed: %s", e)

    return None, None, "rule_based_fallback"


# Train once at module load; reused across requests.
_MODEL, _EXPLAINER, _MODEL_TYPE = _train_model()
logger.info("Risk model initialised: %s", _MODEL_TYPE)


# --------------------------------------------------------------------------- #
#  Public API                                                                  #
# --------------------------------------------------------------------------- #

def predict_risk(
    entity_id: str,
    features: dict,
    log_to_mlflow: bool = False,
) -> RiskPrediction:
    """Score an entity's risk and explain the score with SHAP.

    Parameters
    ----------
    entity_id : str
        Identifier echoed back in the response.
    features : dict
        {transaction_amount, account_age_days, failed_logins, country_risk}.
    log_to_mlflow : bool
        If True and MLflow is available, log features + score + SHAP values.
    """
    if _MODEL is None or _EXPLAINER is None:
        return _predict_risk_rule_based(entity_id, features)

    X = _features_to_vector(features)

    # 1. Predict probability — use predict_proba if the model supports it
    try:
        proba = float(_MODEL.predict_proba(X)[0, 1])
    except Exception:
        proba = float(_MODEL.predict(X)[0])
    risk_score = round(min(max(proba, 0.0), 1.0), 3)

    # 2. SHAP values — exact Shapley contributions per feature
    try:
        shap_values_raw = _EXPLAINER.shap_values(X)
        if isinstance(shap_values_raw, list):
            shap_values = shap_values_raw[1] if len(shap_values_raw) > 1 else shap_values_raw[0]
        else:
            shap_values = shap_values_raw
        shap_values = np.array(shap_values).flatten()[: len(FEATURE_NAMES)]

        base_value = _EXPLAINER.expected_value
        if hasattr(base_value, "__len__"):
            base_value = float(base_value[1]) if len(base_value) > 1 else float(base_value[0])
        base_value = float(base_value)
    except Exception as e:  # pragma: no cover
        logger.warning("SHAP failed, falling back to rule-based explanations: %s", e)
        return _predict_risk_rule_based(entity_id, features)

    # 3. Build explanations ordered by |SHAP contribution|
    explanations: list[dict[str, Any]] = []
    for i, feature_name in enumerate(FEATURE_NAMES):
        contribution = float(shap_values[i])
        explanations.append({
            "feature": feature_name,
            "value": float(X[0, i]),
            "shap_value": round(contribution, 4),
            "contribution": round(contribution, 4),
            "direction": "increases_risk" if contribution > 0 else "decreases_risk",
        })
    explanations.sort(key=lambda e: abs(e["shap_value"]), reverse=True)

    # 4. Classify risk level
    if risk_score >= 0.7:
        level = "high"
    elif risk_score >= 0.4:
        level = "medium"
    else:
        level = "low"

    # 5. MLflow — reproducibility
    mlflow_run_id = None
    if log_to_mlflow and MLFLOW_AVAILABLE:
        try:
            uri = os.environ.get("MLFLOW_TRACKING_URI")
            if uri:
                mlflow.set_tracking_uri(uri)
            mlflow.set_experiment(os.environ.get("MLFLOW_EXPERIMENT_NAME", "agentos-risk-model"))
            with mlflow.start_run(run_name="risk_prediction") as run:
                mlflow_run_id = run.info.run_id
                mlflow.log_param("entity_id", entity_id)
                mlflow.log_param("model_type", _MODEL_TYPE)
                for name, val in zip(FEATURE_NAMES, X[0]):
                    mlflow.log_param(f"feature_{name}", float(val))
                mlflow.log_metric("risk_score", risk_score)
                for name, s in zip(FEATURE_NAMES, shap_values):
                    mlflow.log_metric(f"shap_{name}", float(s))
        except Exception as e:  # pragma: no cover
            logger.warning("MLflow logging failed: %s", e)

    return RiskPrediction(
        entity_id=entity_id,
        risk_score=risk_score,
        risk_level=level,
        explanations=explanations,
        model_type=_MODEL_TYPE,
        shap_base_value=round(base_value, 4),
        mlflow_run_id=mlflow_run_id,
    )


# --------------------------------------------------------------------------- #
#  Rule-based fallback (original behaviour)                                    #
# --------------------------------------------------------------------------- #

def _predict_risk_rule_based(entity_id: str, features: dict) -> RiskPrediction:
    """Original rule-based scorer kept as a last-resort fallback."""
    score = 0.0
    explanations: list[dict[str, Any]] = []

    amount = features.get("transaction_amount", 0)
    if amount > 10000:
        c = 0.3; score += c
        explanations.append({"feature": "transaction_amount", "value": amount,
                             "contribution": c, "reason": "> $10k threshold"})
    elif amount > 5000:
        c = 0.15; score += c
        explanations.append({"feature": "transaction_amount", "value": amount,
                             "contribution": c, "reason": "> $5k threshold"})

    age = features.get("account_age_days", 365)
    if age < 30:
        c = 0.25; score += c
        explanations.append({"feature": "account_age_days", "value": age,
                             "contribution": c, "reason": "< 30 days old"})

    logins = features.get("failed_logins", 0)
    if logins > 5:
        c = 0.2; score += c
        explanations.append({"feature": "failed_logins", "value": logins,
                             "contribution": c, "reason": "High failed logins"})

    country_risk = features.get("country_risk", 0.0)
    if country_risk > 0.5:
        c = country_risk * 0.25; score += c
        explanations.append({"feature": "country_risk", "value": country_risk,
                             "contribution": round(c, 3),
                             "reason": "Elevated country risk"})

    score = min(score, 1.0)
    level = "high" if score >= 0.7 else ("medium" if score >= 0.4 else "low")
    explanations.sort(key=lambda e: e["contribution"], reverse=True)

    return RiskPrediction(
        entity_id=entity_id,
        risk_score=round(score, 3),
        risk_level=level,
        explanations=explanations,
        model_type="rule_based_fallback",
    )
