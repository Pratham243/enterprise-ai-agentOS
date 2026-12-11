# AI Coding Assistant Guidelines (GitHub Copilot / Claude / Gemini)

This repository is engineered using AI-assisted development workflows (**GitHub Copilot in VS Code**, **Claude**, and **Gemini**) with strict engineering guardrails:

1. **Context & Prompt Engineering:** Keep API contracts in Pydantic v2 (`backend/app/api/routes/`) and TypeScript (`frontend/src/types/agentos.ts`, `mcp-gateway/src/server.ts`) strongly typed so AI assistants generate schema-safe code.
2. **Testing & Governance:** Every new endpoint or agent node must include `pytest` unit/integration tests (`tests/`) and pass `.github/workflows/ci.yml` before merge.
3. **Security & IAM:** Never bypass OAuth 2.0 / RBAC dependencies (`require_role`, `oauth.py`) or log secrets.
