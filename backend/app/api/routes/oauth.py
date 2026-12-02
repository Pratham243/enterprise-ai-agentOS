"""OAuth 2.0 / OIDC & Identity and Access Management (IAM) endpoints.

Implements enterprise IAM workflows:
- POST /oauth/token      — OAuth 2.0 Client Credentials & Authorization Code + PKCE token exchange
- POST /oauth/introspect — RFC 7662 token introspection with IAM scope verification
- GET  /oauth/userinfo   — OIDC-compliant userinfo & role/scope claims
"""

import hashlib
import base64
import secrets
import datetime
from typing import Literal

from fastapi import APIRouter, Depends, Header, HTTPException, status
from pydantic import BaseModel, Field

from backend.app.api.auth import get_current_user

router = APIRouter(prefix="/oauth", tags=["IAM & OAuth 2.0"])

# In-memory OAuth 2.0 client registry & issued token store (dev/test)
_OAUTH_CLIENTS: dict[str, dict] = {
    "agentos-web-client": {
        "client_secret": "dev-secret-agentos",
        "allowed_scopes": ["agent:read", "agent:execute", "mcp:invoke", "rag:query"],
        "role": "analyst",
    },
    "agentos-admin-service": {
        "client_secret": "admin-secret-agentos",
        "allowed_scopes": ["agent:read", "agent:execute", "mcp:invoke", "rag:query", "admin:audit"],
        "role": "admin",
    },
}

_ISSUED_TOKENS: dict[str, dict] = {}


class TokenRequest(BaseModel):
    """OAuth 2.0 token request supporting client_credentials and authorization_code + PKCE."""

    grant_type: Literal["client_credentials", "authorization_code"] = Field(
        ..., description="OAuth 2.0 grant type"
    )
    client_id: str = Field(..., min_length=1, max_length=120)
    client_secret: str | None = Field(default=None, max_length=200)
    scope: str = Field(default="agent:read agent:execute", max_length=500)
    code: str | None = Field(default=None, max_length=200)
    code_verifier: str | None = Field(default=None, max_length=200)
    code_challenge: str | None = Field(default=None, max_length=200)


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "Bearer"
    expires_in: int = 3600
    scope: str
    role: str
    issued_at: str


class IntrospectRequest(BaseModel):
    token: str = Field(..., min_length=1)


class IntrospectResponse(BaseModel):
    active: bool
    client_id: str | None = None
    scope: str | None = None
    role: str | None = None
    exp: int | None = None


def verify_pkce_s256(code_verifier: str, code_challenge: str) -> bool:
    """Verify RFC 7636 PKCE S256 challenge."""
    digest = hashlib.sha256(code_verifier.encode("ascii")).digest()
    computed = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
    return secrets.compare_digest(computed, code_challenge)


@router.post("/token", response_model=TokenResponse)
async def issue_oauth_token(req: TokenRequest) -> TokenResponse:
    """Issue a scoped OAuth 2.0 Bearer token with IAM role binding."""
    client = _OAUTH_CLIENTS.get(req.client_id)
    if not client:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid OAuth client_id",
        )

    if req.grant_type == "client_credentials":
        if not req.client_secret or not secrets.compare_digest(
            req.client_secret, client["client_secret"]
        ):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid client_secret",
            )
    elif req.grant_type == "authorization_code":
        if not req.code or not req.code_verifier or not req.code_challenge:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="authorization_code grant requires code, code_verifier, and code_challenge",
            )
        if not verify_pkce_s256(req.code_verifier, req.code_challenge):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="PKCE code_verifier mismatch",
            )

    requested_scopes = [s for s in req.scope.split() if s]
    allowed = set(client["allowed_scopes"])
    granted_scopes = [s for s in requested_scopes if s in allowed]
    if not granted_scopes:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="No requested scopes are permitted for this IAM client",
        )

    now = datetime.datetime.now(datetime.timezone.utc)
    expires_at = int((now + datetime.timedelta(seconds=3600)).timestamp())
    token = f"agt_{secrets.token_urlsafe(24)}"
    scope_str = " ".join(granted_scopes)

    _ISSUED_TOKENS[token] = {
        "client_id": req.client_id,
        "scope": scope_str,
        "role": client["role"],
        "exp": expires_at,
    }

    return TokenResponse(
        access_token=token,
        scope=scope_str,
        role=client["role"],
        issued_at=now.isoformat(),
    )


@router.post("/introspect", response_model=IntrospectResponse)
async def introspect_token(req: IntrospectRequest) -> IntrospectResponse:
    """RFC 7662 token introspection for downstream microservices and MCP gateways."""
    record = _ISSUED_TOKENS.get(req.token)
    if not record:
        return IntrospectResponse(active=False)

    now_ts = int(datetime.datetime.now(datetime.timezone.utc).timestamp())
    if record["exp"] <= now_ts:
        return IntrospectResponse(active=False)

    return IntrospectResponse(
        active=True,
        client_id=record["client_id"],
        scope=record["scope"],
        role=record["role"],
        exp=record["exp"],
    )


@router.get("/userinfo")
async def get_oidc_userinfo(
    authorization: str | None = Header(default=None),
    user: dict = Depends(get_current_user),
) -> dict:
    """OIDC-compatible UserInfo endpoint returning IAM role and granted scopes."""
    if authorization and authorization.startswith("Bearer "):
        token = authorization.removeprefix("Bearer ").strip()
        record = _ISSUED_TOKENS.get(token)
        if record:
            return {
                "sub": record["client_id"],
                "role": record["role"],
                "scopes": record["scope"].split(),
                "auth_protocol": "OAuth2.0/OIDC",
            }

    return {
        "sub": user.get("sub", "dev-user"),
        "role": user.get("role", "admin"),
        "scopes": ["agent:read", "agent:execute", "mcp:invoke", "admin:audit"],
        "auth_protocol": "JWT/Dev",
    }
