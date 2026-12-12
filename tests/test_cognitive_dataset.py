"""Tests for neuro-symbolic cognitive evaluation & trial-level dataset curation."""

from backend.app.services.cognitive_dataset import (
    SpatialTrialRecord,
    evaluate_cognitive_trial,
    summarize_dataset,
)


def test_neuro_symbolic_cognitive_evaluation():
    trial = SpatialTrialRecord(
        trial_id="T-101",
        participant_age_group="26-35",
        environment_type="interior",
        spatial_features=["narrow_corridor", "low_daylight"],
        wayfinding_time_sec=62.5,
        affect_valence=-0.4,
        comfort_rating=2,
        qualitative_note="Participant hesitated at unmarked junction.",
    )
    res = evaluate_cognitive_trial(trial)
    assert res.symbolic_state == "DISORIENTATION_STRESS"
    assert 0.0 <= res.neural_comfort_score <= 1.0
    assert "landmark" in res.recommended_intervention


def test_dataset_summary_metrics():
    trials = [
        SpatialTrialRecord(
            trial_id="T-1",
            participant_age_group="18-25",
            environment_type="architectural",
            wayfinding_time_sec=20.0,
            affect_valence=0.6,
            comfort_rating=6,
        ),
        SpatialTrialRecord(
            trial_id="T-2",
            participant_age_group="36-50",
            environment_type="urban",
            wayfinding_time_sec=30.0,
            affect_valence=0.2,
            comfort_rating=4,
        ),
    ]
    summary = summarize_dataset(trials)
    assert summary["total_trials"] == 2
    assert summary["mean_wayfinding_sec"] == 25.0
    assert summary["environments"] == ["architectural", "urban"]
