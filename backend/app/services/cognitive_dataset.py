"""Neuro-symbolic cognitive architecture & behavioral dataset curation module.

Implements:
- Soar-inspired symbolic production rules combined with neural relevance scoring
- Trial-level behavioral/spatial dataset standardization & metadata annotation
- Quantitative & qualitative research summary metrics
"""

from typing import Literal
from pydantic import BaseModel, Field


class SpatialTrialRecord(BaseModel):
    """Standardized trial-level environmental psychology & spatial experience record."""

    trial_id: str = Field(..., min_length=1)
    participant_age_group: Literal["18-25", "26-35", "36-50", "50+"]
    environment_type: Literal["architectural", "interior", "urban"]
    spatial_features: list[str] = Field(default_factory=list)
    wayfinding_time_sec: float = Field(..., gt=0.0)
    affect_valence: float = Field(..., ge=-1.0, le=1.0)
    comfort_rating: int = Field(..., ge=1, le=7)
    qualitative_note: str = Field(default="")


class NeuroSymbolicEvaluation(BaseModel):
    """Combined symbolic rule + neural-score cognitive assessment for a spatial trial."""

    trial_id: str
    symbolic_state: str
    neural_comfort_score: float
    recommended_intervention: str


def evaluate_cognitive_trial(trial: SpatialTrialRecord) -> NeuroSymbolicEvaluation:
    """Apply Soar-style symbolic production rules + quantitative scoring to a spatial trial."""
    # Symbolic production rules (working memory -> operator selection)
    if trial.wayfinding_time_sec > 45.0 and trial.affect_valence < 0.0:
        symbolic_state = "DISORIENTATION_STRESS"
        intervention = "Add high-salience landmark cues and simplify corridor branching"
    elif trial.comfort_rating >= 5 and trial.affect_valence >= 0.3:
        symbolic_state = "RESTORATIVE_FLOW"
        intervention = "Preserve daylighting and spatial openness parameters"
    else:
        symbolic_state = "NEUTRAL_NAVIGATION"
        intervention = "Monitor cognitive load across additional participant trials"

    # Normalized quantitative comfort composite [0, 1]
    neural_score = round(
        0.6 * ((trial.comfort_rating - 1) / 6.0) + 0.4 * ((trial.affect_valence + 1.0) / 2.0),
        3,
    )

    return NeuroSymbolicEvaluation(
        trial_id=trial.trial_id,
        symbolic_state=symbolic_state,
        neural_comfort_score=neural_score,
        recommended_intervention=intervention,
    )


def summarize_dataset(trials: list[SpatialTrialRecord]) -> dict:
    """Compute quantitative research statistics over curated trial-level datasets."""
    if not trials:
        return {"total_trials": 0, "mean_wayfinding_sec": 0.0, "mean_comfort": 0.0}

    n = len(trials)
    return {
        "total_trials": n,
        "mean_wayfinding_sec": round(sum(t.wayfinding_time_sec for t in trials) / n, 2),
        "mean_comfort": round(sum(t.comfort_rating for t in trials) / n, 2),
        "environments": sorted({t.environment_type for t in trials}),
    }
