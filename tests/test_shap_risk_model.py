"""Tests for the SHAP-based risk model."""

import pytest

from backend.app.services.risk_model import predict_risk, FEATURE_NAMES


def test_high_risk_profile_scores_high():
    """A known-high-risk feature profile should land in the high-risk band."""
    r = predict_risk("user_hi", {
        "transaction_amount": 15000,
        "account_age_days": 5,
        "failed_logins": 8,
        "country_risk": 0.9,
    })
    assert r.risk_score >= 0.7
    assert r.risk_level == "high"


def test_low_risk_profile_scores_low():
    """Established account, small transaction → low risk."""
    r = predict_risk("user_lo", {
        "transaction_amount": 50,
        "account_age_days": 1200,
        "failed_logins": 0,
        "country_risk": 0.05,
    })
    assert r.risk_score < 0.5


def test_explanations_cover_all_features():
    """SHAP explanations should be returned for every feature."""
    r = predict_risk("user_x", {
        "transaction_amount": 5000,
        "account_age_days": 100,
        "failed_logins": 2,
        "country_risk": 0.3,
    })
    returned = {e["feature"] for e in r.explanations}
    assert returned == set(FEATURE_NAMES)


def test_explanations_sorted_by_absolute_contribution():
    """Top explanation should have the largest |shap_value|."""
    r = predict_risk("user_y", {
        "transaction_amount": 8000,
        "account_age_days": 20,
        "failed_logins": 4,
        "country_risk": 0.6,
    })
    vals = [abs(e["shap_value"]) for e in r.explanations if "shap_value" in e]
    assert vals == sorted(vals, reverse=True)


def test_model_type_identifies_backend():
    """Result should name which model+explainer combination ran."""
    r = predict_risk("u", {"transaction_amount": 100})
    assert r.model_type in {
        "xgboost+shap_tree",
        "sklearn_gbt+shap_tree",
        "rule_based_fallback",
    }
