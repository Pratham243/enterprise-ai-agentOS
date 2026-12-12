"""Tests for Context Engineering Memory Manager, GraphQL endpoint, and AWS Bedrock/S3/IAM metadata."""

import pytest
from httpx import ASGITransport, AsyncClient


@pytest.mark.asyncio
async def test_context_memory_and_graphql_query():
    from backend.app.main import app

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        store_resp = await client.post(
            "/api/v1/context/memory",
            json={
                "session_id": "bmw-ipa-session-01",
                "modality": "voice",
                "content": "Driver prefers cabin temperature at 21C and shortest scenic route.",
                "relevance_score": 0.95,
            },
        )
        assert store_resp.status_code == 200
        assert store_resp.json()["modality"] == "voice"

        gql_resp = await client.post(
            "/api/v1/context/graphql",
            json={
                "query": '{ contextMemories(sessionId: "bmw-ipa-session-01", modality: "voice") { content modality } awsRuntime { region services } }'
            },
        )
        assert gql_resp.status_code == 200
        payload = gql_resp.json()["data"]
        assert len(payload["contextMemories"]) >= 1
        assert "Amazon Bedrock" in payload["awsRuntime"]["services"]
        assert "IAM" in payload["awsRuntime"]["services"]
        assert "S3" in payload["awsRuntime"]["services"]
