"""Tests for the planning + reflection mechanism in the full workflow."""

import pytest

from backend.app.workflows.graph import build_full_workflow, LANGGRAPH_AVAILABLE
from backend.app.workflows.nodes import (
    plan_node, reflect_node, reflect_route,
    REFLECTION_PASS_THRESHOLD, MAX_REFLECTION_ITERATIONS,
)


@pytest.mark.asyncio
async def test_plan_node_produces_steps_and_rationale():
    out = await plan_node({"question": "Explain our refund policy"})
    assert "plan" in out
    assert isinstance(out["plan"], list) and len(out["plan"]) >= 2
    assert "plan_rationale" in out
    assert out["reflection_iteration"] == 0


@pytest.mark.asyncio
async def test_reflect_node_sets_score_and_notes():
    out = await reflect_node({
        "question": "Q",
        "answer": "A short answer.",
        "context": "Context.",
    })
    assert "reflection_score" in out
    assert 0.0 <= out["reflection_score"] <= 1.0
    assert "reflection_notes" in out
    assert out["reflection_iteration"] >= 1


def test_reflect_route_loops_when_score_low():
    state = {"reflection_score": 0.1, "reflection_iteration": 0}
    assert reflect_route(state) == "refine"


def test_reflect_route_ends_when_score_high():
    state = {"reflection_score": 0.95, "reflection_iteration": 1}
    assert reflect_route(state) == "done"


def test_reflect_route_ends_when_cap_reached():
    state = {
        "reflection_score": 0.1,
        "reflection_iteration": MAX_REFLECTION_ITERATIONS,
    }
    assert reflect_route(state) == "done"


@pytest.mark.asyncio
async def test_full_workflow_runs_planning_through_reflection():
    graph = build_full_workflow()
    result = await graph.run({"question": "Explain the refund policy."})

    assert "plan" in result and isinstance(result["plan"], list)
    assert "reflection_score" in result
    assert result.get("error") in (None, "")

    # The step trace should include both plan and reflect nodes
    steps = result.get("steps") or []
    node_names = {s.get("node") for s in steps if isinstance(s, dict)}
    assert "plan" in node_names
    assert "reflect" in node_names
    assert "synthesize" in node_names


def test_langgraph_is_available_and_used():
    """Confirm the real LangGraph package is in use."""
    assert LANGGRAPH_AVAILABLE, "langgraph not installed — run pip install langgraph"
    g = build_full_workflow()
    assert g.engine == "langgraph"
