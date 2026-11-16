"""Orchestrator — coordinates multiple specialist agents via A2A messaging.

The orchestrator is the team manager. It:
1. Receives a question from the user.
2. Decides which specialist(s) to involve (planning).
3. Delegates subtasks to them via explicit Agent-to-Agent (A2A) messages.
4. Collects and merges their results.
5. Returns a unified answer plus the full A2A message trail.

A2A messaging
-------------
Rather than agents calling each other's methods directly, every delegation
is wrapped in an ``A2AMessage`` carrying sender, receiver, task, and result.
This creates an auditable trail (``MultiAgentResult.a2a_messages``) and
matches the Agent-to-Agent pattern described on the resume: specialist
agents talking to each other through a uniform protocol instead of
hard-coded method calls.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Optional

from backend.app.agents.base import AgentResult, BaseAgent
from backend.app.agents.router import _classify


# --------------------------------------------------------------------------- #
#  A2A message envelope                                                        #
# --------------------------------------------------------------------------- #

@dataclass
class A2AMessage:
    """One agent-to-agent message in the communication trail."""

    sender: str                   # e.g. "orchestrator"
    receiver: str                 # e.g. "research_agent"
    task: str                     # Natural-language task description
    payload: dict                 # Structured arguments (e.g. the question)
    response: Optional[str] = None
    response_meta: dict = field(default_factory=dict)
    timestamp: float = field(default_factory=time.time)

    def to_dict(self) -> dict:
        return {
            "sender":   self.sender,
            "receiver": self.receiver,
            "task":     self.task,
            "payload":  self.payload,
            "response": self.response,
            "response_meta": self.response_meta,
            "timestamp": self.timestamp,
        }


# --------------------------------------------------------------------------- #
#  Multi-agent result                                                          #
# --------------------------------------------------------------------------- #

@dataclass
class MultiAgentResult:
    """The combined result from multiple agents with A2A trail."""

    question: str
    answer: str
    agents_used: list[str] = field(default_factory=list)
    agent_results: list[dict] = field(default_factory=list)
    steps: list[dict] = field(default_factory=list)
    a2a_messages: list[dict] = field(default_factory=list)


# --------------------------------------------------------------------------- #
#  Orchestrator                                                                #
# --------------------------------------------------------------------------- #

class Orchestrator:
    """Multi-agent coordinator using A2A messaging.

    Register specialist agents, then call ``run()`` with a question.
    The orchestrator plans which specialist(s) to invoke, sends them
    A2A messages, and compiles their outputs. Multi-agent workflows
    (e.g. researcher → analyst → synthesiser) can be composed by
    calling ``send_a2a`` repeatedly.
    """

    name = "orchestrator"

    def __init__(self) -> None:
        self._agents: dict[str, BaseAgent] = {}

    def register(self, category: str, agent: BaseAgent) -> None:
        """Register a specialist agent for a category."""
        self._agents[category] = agent

    @property
    def available_agents(self) -> list[str]:
        return list(self._agents.keys())

    # ------------------------------------------------------------------ #
    #  A2A primitive — one hop                                             #
    # ------------------------------------------------------------------ #

    async def send_a2a(
        self,
        receiver_category: str,
        task: str,
        question: str,
    ) -> A2AMessage:
        """Send one A2A message from the orchestrator to a specialist."""
        message = A2AMessage(
            sender=self.name,
            receiver=receiver_category,
            task=task,
            payload={"question": question},
        )

        agent = self._agents.get(receiver_category)
        if agent is None:
            message.response = f"No agent registered for category: {receiver_category}"
            message.response_meta = {"status": "no_agent"}
            return message

        try:
            result: AgentResult = await agent.run(question)
            message.response = result.answer
            message.response_meta = {
                "status":    "ok",
                "agent":     agent.name,
                "tool_used": result.tool_used,
                "steps":     result.steps,
            }
        except Exception as e:  # pragma: no cover
            message.response = f"Agent error: {e}"
            message.response_meta = {"status": "error", "error_type": type(e).__name__}
        return message

    # ------------------------------------------------------------------ #
    #  Main run                                                             #
    # ------------------------------------------------------------------ #

    async def run(self, question: str) -> MultiAgentResult:
        """Route a question through the right specialist(s) using A2A."""
        category = _classify(question)
        steps = [{"action": "orchestrate", "category": category, "protocol": "A2A"}]
        a2a_trail: list[A2AMessage] = []

        # Primary hop — orchestrator → specialist
        primary = await self.send_a2a(
            receiver_category=category,
            task=f"Answer this {category.upper()}-style question using your tools.",
            question=question,
        )
        a2a_trail.append(primary)

        if primary.response_meta.get("status") != "ok":
            return MultiAgentResult(
                question=question,
                answer=primary.response or "No response from specialist agent.",
                steps=steps,
                a2a_messages=[m.to_dict() for m in a2a_trail],
            )

        # Optional secondary hop — analyst cross-check for RAG answers
        # (demonstrates true multi-agent A2A collaboration)
        secondary_results: list[A2AMessage] = []
        if category == "rag" and "analyst" in self._agents and "analyst" != category:
            analyst_msg = await self.send_a2a(
                receiver_category="analyst",
                task=(
                    f"Review this answer from the researcher and add any "
                    f"relevant quantitative context from the database.\n"
                    f"Researcher's answer: {primary.response[:600]}"
                ),
                question=question,
            )
            secondary_results.append(analyst_msg)
            a2a_trail.append(analyst_msg)

        # Combine answers
        answer = primary.response or ""
        if secondary_results and secondary_results[0].response_meta.get("status") == "ok":
            answer += (
                "\n\n---\n*Analyst cross-check:* "
                f"{secondary_results[0].response}"
            )

        agents_used = [primary.response_meta.get("agent", category)]
        agent_results = [{
            "agent":     primary.response_meta.get("agent", category),
            "tool_used": primary.response_meta.get("tool_used"),
            "output":    primary.response,
        }]
        for s in secondary_results:
            agents_used.append(s.response_meta.get("agent", s.receiver))
            agent_results.append({
                "agent":     s.response_meta.get("agent", s.receiver),
                "tool_used": s.response_meta.get("tool_used"),
                "output":    s.response,
            })

        combined_steps = steps + primary.response_meta.get("steps", [])
        for s in secondary_results:
            combined_steps += s.response_meta.get("steps", [])

        return MultiAgentResult(
            question=question,
            answer=answer,
            agents_used=agents_used,
            agent_results=agent_results,
            steps=combined_steps,
            a2a_messages=[m.to_dict() for m in a2a_trail],
        )
