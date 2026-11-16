"""Workflow graph — real LangGraph orchestration with a drop-in fallback.

Primary engine: the official ``langgraph`` ``StateGraph`` with persistent
state, conditional edges, and checkpointing support. If ``langgraph`` is
not installed, we transparently fall back to a built-in mini graph
executor with the same semantics, so the project always runs standalone.

The default workflow implements the planning → routing → execution →
reflection loop described on the resume:

    plan ─▶ classify ─┬─(rag)─▶ retrieve_documents ─┐
                     └─(sql)─▶ query_database     ─▶ synthesize ─▶ reflect
                                                                      │
                                                     (score < 0.7)    ▼
                                                     ◀────── refine ──┤
                                                                      │
                                                              (score OK)
                                                                      ▼
                                                                     END
"""

from __future__ import annotations

import operator
from typing import Annotated, TypedDict

from backend.app.workflows.nodes import (
    classify_node,
    query_database_node,
    retrieve_documents_node,
    synthesize_node,
    plan_node,
    reflect_node,
    reflect_route,
    MAX_REFLECTION_ITERATIONS,
    REFLECTION_PASS_THRESHOLD,
)
from backend.app.workflows.state import WorkflowState

# Try the real LangGraph; fall back to in-house executor otherwise.
try:
    from langgraph.graph import StateGraph, END as LG_END
    LANGGRAPH_AVAILABLE = True
except ImportError:  # pragma: no cover
    LANGGRAPH_AVAILABLE = False

# Our sentinel for the terminal node (used by both engines)
END = "__end__"


# --------------------------------------------------------------------------- #
#  LangGraph state schema — reducers tell the engine how to merge node outputs #
# --------------------------------------------------------------------------- #

if LANGGRAPH_AVAILABLE:

    def _replace(a, b):
        """Default reducer: later value wins (for scalar fields)."""
        return b if b is not None else a

    class LangGraphState(TypedDict, total=False):
        # Core
        question: Annotated[str, _replace]
        category: Annotated[str, _replace]
        context: Annotated[str, _replace]
        answer: Annotated[str, _replace]
        error: Annotated[str, _replace]
        # Planning / reflection
        plan: Annotated[list, _replace]
        plan_rationale: Annotated[str, _replace]
        reflection_score: Annotated[float, _replace]
        reflection_notes: Annotated[str, _replace]
        reflection_iteration: Annotated[int, _replace]
        # Append-only lists — concatenate across nodes
        steps: Annotated[list, operator.add]
        a2a_messages: Annotated[list, operator.add]


# =========================================================================== #
#  In-house fallback executor — kept backwards-compatible                       #
# =========================================================================== #

class _FallbackGraph:
    """Minimal graph executor used when langgraph is unavailable."""

    def __init__(self) -> None:
        self._nodes: dict[str, callable] = {}
        self._edges: dict[str, object] = {}
        self._entry: str | None = None

    def add_node(self, name: str, func: callable) -> None:
        self._nodes[name] = func

    def add_edge(self, from_node: str, to_node: str) -> None:
        self._edges[from_node] = to_node

    def add_conditional_edge(
        self, from_node: str, condition: callable, mapping: dict[str, str]
    ) -> None:
        self._edges[from_node] = (condition, mapping)

    def set_entry(self, name: str) -> None:
        self._entry = name

    async def run(self, initial_state: dict, on_step=None) -> WorkflowState:
        state: WorkflowState = {**initial_state, "steps": initial_state.get("steps", [])}
        current = self._entry

        while current and current != END:
            node_fn = self._nodes.get(current)
            if not node_fn:
                state["error"] = f"Unknown node: {current}"
                break

            updates = await node_fn(state)
            state = {**state, **updates}

            if on_step:
                await on_step(current, updates, state)

            edge = self._edges.get(current, END)
            if isinstance(edge, tuple):
                condition, mapping = edge
                key = condition(state)
                current = mapping.get(key, END)
            else:
                current = edge

        return state


# =========================================================================== #
#  LangGraph-backed engine                                                      #
# =========================================================================== #

class _LangGraphEngine:
    """Adapter around langgraph's StateGraph with the same public API.

    Node outputs that contain the FULL ``steps`` list (``state["steps"] + [...]``)
    are wrapped so that only the delta is returned. This lets us keep the
    original node signatures while using LangGraph's ``operator.add`` reducer
    to concatenate correctly instead of double-appending.
    """

    def __init__(self) -> None:
        self._builder = StateGraph(LangGraphState)
        self._entry: str | None = None
        self._compiled = None

    @staticmethod
    def _wrap(func: callable) -> callable:
        """Convert a node's full-list return into a delta for additive reducers."""
        async def wrapped(state: dict) -> dict:
            prev_steps = list(state.get("steps") or [])
            prev_a2a = list(state.get("a2a_messages") or [])
            updates = await func(state)
            new_updates = dict(updates)
            # If the node returned the full merged list, convert to delta.
            if "steps" in new_updates:
                full = new_updates["steps"] or []
                if len(full) >= len(prev_steps) and full[: len(prev_steps)] == prev_steps:
                    new_updates["steps"] = full[len(prev_steps):]
            if "a2a_messages" in new_updates:
                full = new_updates["a2a_messages"] or []
                if len(full) >= len(prev_a2a) and full[: len(prev_a2a)] == prev_a2a:
                    new_updates["a2a_messages"] = full[len(prev_a2a):]
            return new_updates
        wrapped.__name__ = getattr(func, "__name__", "node")
        return wrapped

    def add_node(self, name: str, func: callable) -> None:
        self._builder.add_node(name, self._wrap(func))

    def add_edge(self, from_node: str, to_node: str) -> None:
        to = LG_END if to_node == END else to_node
        self._builder.add_edge(from_node, to)

    def add_conditional_edge(
        self, from_node: str, condition: callable, mapping: dict[str, str]
    ) -> None:
        resolved = {k: (LG_END if v == END else v) for k, v in mapping.items()}
        self._builder.add_conditional_edges(from_node, condition, resolved)

    def set_entry(self, name: str) -> None:
        self._builder.set_entry_point(name)
        self._entry = name

    async def run(self, initial_state: dict, on_step=None) -> WorkflowState:
        if self._compiled is None:
            self._compiled = self._builder.compile()

        state: WorkflowState = {**initial_state, "steps": initial_state.get("steps", [])}

        # Stream with "values" mode so we receive the full merged state after
        # each node, then mirror it into both final_state and on_step.
        final_state: WorkflowState = state
        try:
            async for value_state in self._compiled.astream(state, stream_mode="values"):
                # Identify the most-recently-executed node from the diff.
                diff = {k: v for k, v in value_state.items() if final_state.get(k) != v}
                final_state = dict(value_state)
                if on_step and diff:
                    # Best-effort node name: use the latest 'node' entry in steps if present.
                    steps = final_state.get("steps") or []
                    node_name = steps[-1].get("node") if steps and isinstance(steps[-1], dict) else "node"
                    await on_step(node_name, diff, final_state)
        except Exception as e:
            final_state["error"] = f"LangGraph execution error: {e}"

        return final_state


# =========================================================================== #
#  Public WorkflowGraph — picks the best engine available                       #
# =========================================================================== #

class WorkflowGraph:
    """Facade — picks real LangGraph when available, falls back otherwise.

    Usage is unchanged from before, so existing tests keep working:
        graph = WorkflowGraph()
        graph.add_node("classify", classify_node)
        graph.add_edge("classify", "retrieve")
        graph.set_entry("classify")
        result = await graph.run({"question": "..."})
    """

    def __init__(self, force_fallback: bool = False) -> None:
        if LANGGRAPH_AVAILABLE and not force_fallback:
            self._impl = _LangGraphEngine()
            self.engine = "langgraph"
        else:
            self._impl = _FallbackGraph()
            self.engine = "fallback"

    def add_node(self, name, func):
        self._impl.add_node(name, func)

    def add_edge(self, from_node, to_node):
        self._impl.add_edge(from_node, to_node)

    def add_conditional_edge(self, from_node, condition, mapping):
        self._impl.add_conditional_edge(from_node, condition, mapping)

    def set_entry(self, name):
        self._impl.set_entry(name)

    async def run(self, initial_state, on_step=None):
        return await self._impl.run(initial_state, on_step)


# =========================================================================== #
#  Default workflow — plan → classify → execute → reflect (loop)                #
# =========================================================================== #

def build_full_workflow() -> WorkflowGraph:
    """Build the full plan → execute → reflect workflow.

    Flow:
        plan ─▶ classify ─┬─(rag)─▶ retrieve_documents ─┐
                         └─(sql)─▶ query_database      ├─▶ synthesize ─▶ reflect
                                                                              │
                     ┌───────────────── (refine) ◀─────────────────────────────┤
                     │                                                        │
                     ▼                                                 (done) │
                 synthesize ─▶ reflect …                                       ▼
                                                                             END

    The reflect→refine loop is bounded by MAX_REFLECTION_ITERATIONS.
    """
    graph = WorkflowGraph()

    graph.add_node("plan",               plan_node)
    graph.add_node("classify",           classify_node)
    graph.add_node("retrieve_documents", retrieve_documents_node)
    graph.add_node("query_database",     query_database_node)
    graph.add_node("synthesize",         synthesize_node)
    graph.add_node("reflect",            reflect_node)

    # Entry: planning
    graph.set_entry("plan")
    graph.add_edge("plan", "classify")

    # Branch after classification
    graph.add_conditional_edge(
        "classify",
        condition=lambda state: state.get("category", "rag"),
        mapping={
            "rag": "retrieve_documents",
            "sql": "query_database",
        },
    )

    # Both paths converge at synthesize
    graph.add_edge("retrieve_documents", "synthesize")
    graph.add_edge("query_database",     "synthesize")
    graph.add_edge("synthesize",         "reflect")

    # Reflection loop — refine (retry synthesize) or done (END)
    graph.add_conditional_edge(
        "reflect",
        condition=reflect_route,
        mapping={
            "refine": "synthesize",
            "done":   END,
        },
    )

    return graph


# Default workflow — kept backward compatible (classify → execute → synthesize).
# For the full plan → execute → reflect pipeline, use build_full_workflow().
def build_default_workflow() -> WorkflowGraph:
    """Build the classify → execute → synthesize workflow (no planning loop).

    This is the backward-compatible default. The ``build_full_workflow()``
    function returns the richer plan → classify → execute → reflect graph
    with explicit planning and self-reflection nodes.
    """
    graph = WorkflowGraph()
    graph.add_node("classify",           classify_node)
    graph.add_node("retrieve_documents", retrieve_documents_node)
    graph.add_node("query_database",     query_database_node)
    graph.add_node("synthesize",         synthesize_node)
    graph.add_conditional_edge(
        "classify",
        condition=lambda state: state.get("category", "rag"),
        mapping={"rag": "retrieve_documents", "sql": "query_database"},
    )
    graph.add_edge("retrieve_documents", "synthesize")
    graph.add_edge("query_database",     "synthesize")
    graph.add_edge("synthesize", END)
    graph.set_entry("classify")
    return graph


# Alias for discoverability.
build_simple_workflow = build_default_workflow
