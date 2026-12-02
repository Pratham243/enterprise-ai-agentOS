/// <reference types="vite/client" />

import type {
  AgentQueryRequest,
  AgentQueryResponse,
  EvaluationBenchmark,
  MCPExecuteResponse,
  MCPToolSchema,
  OAuthTokenResponse,
} from "../types/agentos";

const BASE_URL = import.meta.env.VITE_API_URL ?? "http://localhost:8000";

async function requestJson<T>(path: string, options?: RequestInit): Promise<T> {
  const response = await fetch(`${BASE_URL}${path}`, {
    headers: {
      "Content-Type": "application/json",
      ...(options?.headers ?? {}),
    },
    ...options,
  });

  if (!response.ok) {
    throw new Error(`API error ${response.status}: ${await response.text()}`);
  }
  return (await response.json()) as T;
}

export const typedAgentOSClient = {
  queryAgent: (payload: AgentQueryRequest): Promise<AgentQueryResponse> =>
    requestJson<AgentQueryResponse>("/api/v1/agent/query", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  listMCPTools: (): Promise<MCPToolSchema[]> =>
    requestJson<MCPToolSchema[]>("/api/v1/mcp/tools"),

  executeMCPTool: (
    toolName: string,
    args: Record<string, unknown>
  ): Promise<MCPExecuteResponse> =>
    requestJson<MCPExecuteResponse>("/api/v1/mcp/execute", {
      method: "POST",
      body: JSON.stringify({ tool_name: toolName, arguments: args }),
    }),

  issueOAuthToken: (
    clientId: string,
    clientSecret: string,
    scope = "agent:read agent:execute mcp:invoke"
  ): Promise<OAuthTokenResponse> =>
    requestJson<OAuthTokenResponse>("/api/v1/oauth/token", {
      method: "POST",
      body: JSON.stringify({
        grant_type: "client_credentials",
        client_id: clientId,
        client_secret: clientSecret,
        scope,
      }),
    }),

  getEvaluationBenchmark: (): Promise<EvaluationBenchmark> =>
    requestJson<EvaluationBenchmark>("/api/v1/evaluation/benchmark"),
};
