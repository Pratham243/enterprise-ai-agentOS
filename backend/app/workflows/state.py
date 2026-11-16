"""Workflow state — the data object that flows through every graph node.

In LangGraph, state is a TypedDict that every node reads from and writes to.
We define it here so it's shared across all workflow definitions — the same
schema works whether the graph is executed by the real `langgraph` package
or by our in-house fallback engine.

Each field represents a piece of information that accumulates as the
workflow progresses: the original question, the planned steps (planning
mechanism), what category it is, retrieved context, the final answer,
a reflection score (reflection mechanism), and a full trace of steps.
"""

from typing import TypedDict


class WorkflowState(TypedDict, total=False):
    """State that flows through a LangGraph workflow."""

    # Core
    question: str
    category: str              # "rag" or "sql"
    context: str               # Retrieved document chunks or query results
    answer: str                # The final synthesised answer
    steps: list[dict]          # Trace of what happened at each node
    error: str | None          # Set if something goes wrong

    # Planning mechanism (resume-aligned)
    plan: list[str]            # Steps the planner chose to run
    plan_rationale: str        # Why the planner chose this plan

    # Reflection mechanism (resume-aligned)
    reflection_score: float    # 0.0 (bad) to 1.0 (good)
    reflection_notes: str      # What was wrong or right about the answer
    reflection_iteration: int  # How many times the reflect→refine loop ran

    # A2A (Agent-to-Agent) communication trail
    a2a_messages: list[dict]   # Messages exchanged between specialist agents
