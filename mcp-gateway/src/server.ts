import http from "node:http";
import crypto from "node:crypto";

export interface MCPToolDefinition {
  name: string;
  description: string;
  provider: "slack" | "notion" | "hubspot" | "agentos";
  inputSchema: Record<string, unknown>;
}

export interface WebhookEvent {
  source: "slack" | "notion" | "hubspot";
  event: string;
  payload: Record<string, unknown>;
  signature?: string;
}

const CUSTOM_MCP_TOOLS: MCPToolDefinition[] = [
  {
    name: "slack_notify",
    description: "Dispatch an agentic workflow alert or approval request to a Slack channel.",
    provider: "slack",
    inputSchema: {
      type: "object",
      properties: {
        channel: { type: "string" },
        message: { type: "string" },
      },
      required: ["channel", "message"],
    },
  },
  {
    name: "notion_sync_report",
    description: "Publish evaluated AI research summaries and metrics to a Notion database.",
    provider: "notion",
    inputSchema: {
      type: "object",
      properties: {
        databaseId: { type: "string" },
        title: { type: "string" },
        summary: { type: "string" },
      },
      required: ["databaseId", "title", "summary"],
    },
  },
  {
    name: "hubspot_crm_enrich",
    description: "Enrich a HubSpot CRM deal or contact record using AgentOS risk & RAG insights.",
    provider: "hubspot",
    inputSchema: {
      type: "object",
      properties: {
        contactId: { type: "string" },
        insights: { type: "string" },
      },
      required: ["contactId", "insights"],
    },
  },
];

export function verifyWebhookSignature(
  rawBody: string,
  signatureHeader: string | undefined,
  secret: string
): boolean {
  if (!signatureHeader) return false;
  const expected = crypto
    .createHmac("sha256", secret)
    .update(rawBody)
    .digest("hex");
  const actual = signatureHeader.replace(/^sha256=/, "");
  return (
    actual.length === expected.length &&
    crypto.timingSafeEqual(Buffer.from(actual), Buffer.from(expected))
  );
}

export function createGatewayServer(
  backendUrl = process.env.AGENTOS_BACKEND_URL ?? "http://localhost:8000"
): http.Server {
  return http.createServer(async (req, res) => {
    res.setHeader("Content-Type", "application/json");

    if (req.method === "GET" && req.url === "/mcp/tools") {
      res.writeHead(200);
      res.end(JSON.stringify({ tools: CUSTOM_MCP_TOOLS, protocol: "MCP/1.0" }));
      return;
    }

    if (req.method === "POST" && req.url === "/webhooks/ingest") {
      const chunks: Buffer[] = [];
      for await (const chunk of req) chunks.push(chunk as Buffer);
      const rawBody = Buffer.concat(chunks).toString("utf8");

      let parsed: WebhookEvent;
      try {
        parsed = JSON.parse(rawBody) as WebhookEvent;
      } catch {
        res.writeHead(400);
        res.end(JSON.stringify({ error: "Invalid JSON webhook payload" }));
        return;
      }

      const secret = process.env.WEBHOOK_SECRET;
      if (secret) {
        const sig = req.headers["x-agentos-signature"] as string | undefined;
        if (!verifyWebhookSignature(rawBody, sig, secret)) {
          res.writeHead(401);
          res.end(JSON.stringify({ error: "Invalid webhook HMAC signature" }));
          return;
        }
      }

      res.writeHead(202);
      res.end(
        JSON.stringify({
          accepted: true,
          source: parsed.source,
          event: parsed.event,
          forwardedTo: `${backendUrl}/api/v1/webhooks/trigger`,
        })
      );
      return;
    }

    res.writeHead(404);
    res.end(JSON.stringify({ error: "Not found" }));
  });
}

if (import.meta.url === `file://${process.argv[1]}`) {
  const port = Number(process.env.MCP_GATEWAY_PORT ?? 8090);
  createGatewayServer().listen(port, () => {
    console.log(`AgentOS TypeScript MCP Gateway listening on :${port}`);
  });
}
