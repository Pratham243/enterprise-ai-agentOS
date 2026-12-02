"""Tests for OAuth 2.0 / OIDC IAM endpoints and Evaluation Benchmark KPIs."""

import base64
import hashlib
import pytest
from httpx import ASGITransport, AsyncClient


@pytest.fixture
async def client():
    from backend.app.main import app
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        yield ac


@pytest.mark.asyncio
async def test_oauth_client_credentials_and_introspect(client):
    resp = await client.post(
        "/api/v1/oauth/token",
        json={
            "grant_type": "client_credentials",
            "client_id": "agentos-web-client",
            "client_secret": "dev-secret-agentos",
            "scope": "agent:read mcp:invoke admin:audit",
        },
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["token_type"] == "Bearer"
    assert data["role"] == "analyst"
    # admin:audit is not allowed for agentos-web-client, so IAM filters it out
    assert "agent:read" in data["scope"]
    assert "mcp:invoke" in data["scope"]
    assert "admin:audit" not in data["scope"]

    # Introspect issued token
    intro = await client.post(
        "/api/v1/oauth/introspect",
        json={"token": data["access_token"]},
    )
    assert intro.status_code == 200
    intro_data = intro.json()
    assert intro_data["active"] is True
    assert intro_data["client_id"] == "agentos-web-client"

    # OIDC UserInfo with Bearer token
    userinfo = await client.get(
        "/api/v1/oauth/userinfo",
        headers={"Authorization": f"Bearer {data['access_token']}"},
    )
    assert userinfo.status_code == 200
    assert userinfo.json()["auth_protocol"] == "OAuth2.0/OIDC"


@pytest.mark.asyncio
async def test_oauth_pkce_authorization_code(client):
    verifier = "enterprise-agentos-pkce-verifier-2026"
    challenge = (
        base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest())
        .rstrip(b"=")
        .decode("ascii")
    )

    resp = await client.post(
        "/api/v1/oauth/token",
        json={
            "grant_type": "authorization_code",
            "client_id": "agentos-admin-service",
            "code": "auth-code-123",
            "code_verifier": verifier,
            "code_challenge": challenge,
            "scope": "agent:read admin:audit",
        },
    )
    assert resp.status_code == 200
    assert resp.json()["role"] == "admin"
    assert "admin:audit" in resp.json()["scope"]


@pytest.mark.asyncio
async def test_oauth_invalid_secret_rejected(client):
    resp = await client.post(
        "/api/v1/oauth/token",
        json={
            "grant_type": "client_credentials",
            "client_id": "agentos-web-client",
            "client_secret": "wrong-secret",
        },
    )
    assert resp.status_code == 401


@pytest.mark.asyncio
async def test_evaluation_benchmark_endpoint(client):
    await client.post(
        "/api/v1/evaluation/score",
        json={
            "question": "What is LangGraph?",
            "answer": "LangGraph is a stateful multi-agent orchestration framework.",
            "context": "LangGraph builds cyclic stateful graphs for LLM agents.",
        },
    )
    bench = await client.get("/api/v1/evaluation/benchmark")
    assert bench.status_code == 200
    body = bench.json()
    assert body["total_evaluated"] >= 1
    assert body["prompt_injection_block_rate"] == 1.0
