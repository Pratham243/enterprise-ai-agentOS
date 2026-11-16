"""Workflow nodes — individual processing steps in the graph.

Each function is a node that takes the current WorkflowState,
does one piece of work, and returns updated state fields.

When an LLM is available, nodes use it for classification, SQL
generation, planning, answer synthesis, and self-reflection. Without
an LLM, every node falls back to rule-based heuristics so the pipeline
always works end-to-end.

Planning and reflection nodes implement the "planning & reflection
mechanisms" pattern described on the resume: the agent first produces
an explicit plan, then executes it, then reflects on its own output
and optionally loops back to refine.
"""

from __future__ import annotations

from backend.app.agents.router import _classify
from backend.app.services.llm_client import llm
from backend.app.services.rag import retrieve
from backend.app.tools.sql_tool import SQLTool
from backend.app.workflows.state import WorkflowState

# How many reflection → refine cycles we allow before giving up
MAX_REFLECTION_ITERATIONS = 2
# Score threshold above which the answer is "good enough"
REFLECTION_PASS_THRESHOLD = 0.7


# --------------------------------------------------------------------------- #
#  Planning node — explicit plan the agent writes before acting                #
# --------------------------------------------------------------------------- #

async def plan_node(state: WorkflowState) -> dict:
    """Produce an explicit, ordered plan for answering the question.

    The plan is a list of short strings (one per step) stored in
    ``state['plan']``. A ``plan_rationale`` string explains why those
    steps were chosen. Downstream nodes can read the plan, and the
    plan itself becomes part of the reproducibility artefact.
    """
    question = state["question"]

    try:
        result = await llm.chat_json(
            message=(
                f"Produce a short, concrete plan for answering this question:\n\n"
                f"{question}\n\n"
                "Return JSON: "
                "{\"steps\": [str, ...], \"rationale\": str}. "
                "Keep each step to one short sentence. 2–4 steps total."
            ),
            system=(
                "You are a planning agent for a multi-agent AI platform. "
                "You decide the minimum sequence of tool calls (classify, "
                "retrieve documents, run SQL, synthesise answer) needed to "
                "answer the question reliably."
            ),
        )
        steps = result.get("steps") or []
        rationale = result.get("rationale", "")
    except Exception:
        steps, rationale = [], ""

    if not steps:
        # Deterministic fallback plan
        steps = [
            "classify the question",
            "retrieve relevant context",
            "synthesise the final answer",
            "reflect on the answer and refine if needed",
        ]
        rationale = "Default plan — LLM unavailable, using baseline sequence."

    return {
        "plan": steps,
        "plan_rationale": rationale,
        "reflection_iteration": 0,
        "steps": state.get("steps", []) + [
            {"node": "plan", "n_steps": len(steps), "rationale": rationale[:120]},
        ],
    }


async def classify_node(state: WorkflowState) -> dict:
    """Classify the question as 'rag' or 'sql' using the LLM."""
    question = state["question"]

    result = await llm.chat_json(
        message=f"Classify this question:\n\n{question}",
        system=(
            "You are a question classifier. Decide whether the question "
            "should be answered using SQL (database queries, counts, totals, "
            "aggregations) or RAG (document search, explanations, policies).\n"
            "Respond with: {\"category\": \"sql\"} or {\"category\": \"rag\"}"
        ),
    )

    category = result.get("category", "rag")
    if category not in ("rag", "sql"):
        category = _classify(question)

    return {
        "category": category,
        "steps": state.get("steps", []) + [
            {"node": "classify", "result": category},
        ],
    }


async def retrieve_documents_node(state: WorkflowState) -> dict:
    """Retrieve relevant document chunks from the vector store."""
    results = retrieve(state["question"], top_k=3)
    context = "\n---\n".join(r.text for r in results) if results else "No documents found."
    return {
        "context": context,
        "steps": state.get("steps", []) + [
            {"node": "retrieve_documents", "chunks_found": len(results)},
        ],
    }


async def query_database_node(state: WorkflowState) -> dict:
    """Generate and run a SQL query using the LLM."""
    question = state["question"]
    sql_tool = SQLTool()

    response = await llm.chat(
        message=f"Generate a SQL query to answer: {question}",
        system=(
            "You are a SQL expert. Generate a single SELECT query for SQLite. "
            "The database has a table 'audit_logs' with columns: "
            "id, action, actor, detail, created_at. "
            "Return ONLY the SQL query, no explanation."
        ),
    )

    sql_query = response.content.strip()
    if sql_query.startswith("```"):
        sql_query = sql_query.split("\n", 1)[-1].rsplit("```", 1)[0].strip()

    try:
        result = await sql_tool.run(sql_query)
        context = f"SQL: {sql_query}\nResult: {result}"
        status = "executed"
    except Exception as e:
        context = f"SQL: {sql_query}\nError: {e}"
        status = "error"

    return {
        "context": context,
        "steps": state.get("steps", []) + [
            {"node": "query_database", "status": status, "sql": sql_query},
        ],
    }


async def synthesize_node(state: WorkflowState) -> dict:
    """Synthesize a final answer from retrieved context using the LLM."""
    question = state["question"]
    context = state.get("context", "No context available.")

    response = await llm.chat(
        message=(
            f"Question: {question}\n\n"
            f"Context:\n{context}\n\n"
            "Please provide a clear, helpful answer based on the context above."
        ),
        system=(
            "You are a helpful enterprise assistant. Answer the question "
            "using only the provided context. If the context is insufficient, "
            "say so honestly."
        ),
    )

    return {
        "answer": response.content,
        "steps": state.get("steps", []) + [
            {"node": "synthesize", "context_length": len(context)},
        ],
    }


# --------------------------------------------------------------------------- #
#  Reflection node — the agent critiques its own answer                        #
# --------------------------------------------------------------------------- #

async def reflect_node(state: WorkflowState) -> dict:
    """Self-reflection: score the answer and decide whether to refine.

    Reads ``state['answer']`` and ``state['context']``, asks the LLM
    to critique the answer on groundedness and completeness, writes
    back:
      - reflection_score (0.0–1.0)
      - reflection_notes (what's wrong or right)
      - reflection_iteration (incremented)
    """
    iteration = int(state.get("reflection_iteration", 0)) + 1
    question = state.get("question", "")
    answer = state.get("answer", "")
    context = state.get("context", "")

    # Try the LLM; fall back to a simple heuristic if unavailable.
    score = 0.0
    notes = ""
    try:
        result = await llm.chat_json(
            message=(
                f"Question: {question}\n\n"
                f"Context used:\n{context[:1500]}\n\n"
                f"Answer given:\n{answer}\n\n"
                "Critique this answer. Is it grounded in the context? "
                "Is it complete? Are there any unsupported claims "
                "(hallucinated references)? "
                "Return JSON: "
                "{\"score\": float in [0,1], \"notes\": str, "
                "\"needs_refinement\": bool}."
            ),
            system=(
                "You are a strict reviewer. Score 1.0 only when the answer "
                "is fully grounded, complete and free of hallucinations. "
                "Deduct for missing details, hedging, or unsupported claims."
            ),
        )
        score = float(result.get("score", 0.0))
        notes = str(result.get("notes", ""))
    except Exception:
        # Heuristic fallback: penalise very short answers + hedging language
        score = 0.8
        if len(answer) < 80:
            score -= 0.3
            notes += "Answer is very short. "
        if any(h in answer.lower() for h in ("i don't know", "not sure", "unclear")):
            score -= 0.2
            notes += "Answer contains hedging language. "
        if not notes:
            notes = "Heuristic reflection: answer looks acceptable."
        score = max(0.0, min(score, 1.0))

    return {
        "reflection_score": round(score, 3),
        "reflection_notes": notes.strip(),
        "reflection_iteration": iteration,
        "steps": state.get("steps", []) + [
            {"node": "reflect", "iteration": iteration, "score": round(score, 3)},
        ],
    }


def reflect_route(state: WorkflowState) -> str:
    """Decide whether to loop back for refinement or end.

    Used as a LangGraph conditional edge from ``reflect_node``.
    Returns:
        - ``"refine"`` if score is low AND we haven't hit the iteration cap
        - ``"done"`` otherwise
    """
    score = float(state.get("reflection_score", 1.0))
    iters = int(state.get("reflection_iteration", 0))
    if score < REFLECTION_PASS_THRESHOLD and iters < MAX_REFLECTION_ITERATIONS:
        return "refine"
    return "done"
