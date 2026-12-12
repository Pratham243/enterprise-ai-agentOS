"""Context Engineering & GraphQL endpoint for multi-modal agent memory management.

- POST /context/memory   — store a multi-modal context memory entry
- POST /context/graphql  — execute GraphQL-style queries over context memories & AWS metadata
"""

import re
from pydantic import BaseModel, Field
from fastapi import APIRouter

from backend.app.services.context_memory import ContextMemoryEntry, context_memory_manager

router = APIRouter(prefix="/context", tags=["Context Engineering & GraphQL"])


class GraphQLQueryRequest(BaseModel):
    query: str = Field(..., min_length=1, max_length=10000)
    variables: dict = Field(default_factory=dict)


@router.post("/memory", response_model=ContextMemoryEntry)
async def add_context_memory(entry: ContextMemoryEntry) -> ContextMemoryEntry:
    """Persist a multi-modal interaction memory for context-aware agents."""
    return context_memory_manager.store_memory(entry)


@router.post("/graphql")
async def execute_context_graphql(req: GraphQLQueryRequest) -> dict:
    """Execute GraphQL queries for contextMemories(sessionId, modality) and awsRuntime."""
    q = req.query.strip()
    data: dict = {}

    if "contextMemories" in q:
        session_id = req.variables.get("sessionId")
        if not session_id:
            m = re.search(r'sessionId\s*:\s*"([^"]+)"', q)
            session_id = m.group(1) if m else "default-session"

        modality = req.variables.get("modality")
        if not modality:
            m_mod = re.search(r'modality\s*:\s*"([^"]+)"', q)
            modality = m_mod.group(1) if m_mod else None

        entries = context_memory_manager.query_context(
            session_id=session_id,
            modality=modality,
        )
        data["contextMemories"] = [e.model_dump() for e in entries]

    if "awsRuntime" in q:
        data["awsRuntime"] = context_memory_manager.get_aws_runtime_metadata()

    return {"data": data}
