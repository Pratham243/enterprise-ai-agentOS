"""Tests for A2A (Agent-to-Agent) messaging in the orchestrator."""

import pytest

from backend.app.agents.base import AgentResult
from backend.app.agents.orchestrator import Orchestrator, A2AMessage


class _StubAgent:
    def __init__(self, name: str, answer: str):
        self.name = name
        self._answer = answer

    async def run(self, question: str) -> AgentResult:
        return AgentResult(
            answer=self._answer,
            tool_used="stub",
            steps=[{"node": "stub", "question": question}],
        )


@pytest.mark.asyncio
async def test_a2a_message_fields_populated():
    """Every A2A hop should carry sender, receiver, task, and response."""
    orch = Orchestrator()
    orch.register("rag", _StubAgent("researcher", "Research result."))

    result = await orch.run("Explain refund policy.")
    assert result.a2a_messages, "No A2A messages recorded"

    msg = result.a2a_messages[0]
    assert msg["sender"] == "orchestrator"
    assert msg["receiver"] == "rag"
    assert msg["task"]
    assert msg["response"] == "Research result."
    assert msg["response_meta"]["status"] == "ok"
    assert msg["response_meta"]["agent"] == "researcher"


@pytest.mark.asyncio
async def test_a2a_analyst_cross_check_runs_for_rag():
    """RAG answers should trigger an analyst follow-up hop when registered."""
    orch = Orchestrator()
    orch.register("rag", _StubAgent("researcher", "Policy says X."))
    orch.register("analyst", _StubAgent("analyst", "DB confirms 42 cases."))

    result = await orch.run("refund policy")
    assert len(result.a2a_messages) == 2
    assert result.a2a_messages[1]["receiver"] == "analyst"
    assert "Analyst cross-check" in result.answer
    assert set(result.agents_used) == {"researcher", "analyst"}


@pytest.mark.asyncio
async def test_a2a_missing_agent_records_error_status():
    """A hop to an unregistered agent should fail cleanly with status."""
    orch = Orchestrator()
    msg = await orch.send_a2a(
        receiver_category="unknown",
        task="do something",
        question="q",
    )
    assert msg.response_meta["status"] == "no_agent"
    assert "No agent registered" in (msg.response or "")
