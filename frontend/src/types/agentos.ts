/**
 * Core TypeScript domain models for Enterprise AI AgentOS.
 * Shared across React UI components, MCP tool invocations, and OAuth 2.0 IAM flows.
 */

export type AgentRole = "research" | "analyst" | "sql" | "orchestrator";
export type IAMRole = "admin" | "analyst" | "viewer";

export interface AgentQueryRequest {
  question: string;
  role?: AgentRole;
  session_id?: string;
}

export interface AgentQueryResponse {
  answer: string;
  agent_used: string;
  latency_ms?: number;
  confidence?: number;
}

export interface MCPToolSchema {
  name: string;
  description: string;
  input_schema: Record<string, unknown>;
}

export interface MCPExecuteResponse {
  tool_name: string;
  result: string | null;
  error: string | null;
}

export interface OAuthTokenResponse {
  access_token: string;
  token_type: "Bearer";
  expires_in: number;
  scope: string;
  role: IAMRole;
  issued_at: string;
}

export interface EvaluationBenchmark {
  total_evaluated: number;
  avg_relevance: number;
  avg_completeness: number;
  avg_safety: number;
  p50_latency_ms: number;
  prompt_injection_block_rate: number;
}
