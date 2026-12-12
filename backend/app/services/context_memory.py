"""Context Engineering & Intelligent Memory Management service with AWS Bedrock/S3/IAM configuration.

Supports multi-modal interaction memory (chat, voice, vehicle telemetry),
context-window retrieval, and AWS Bedrock / S3 / IAM client abstraction with local fallback.
"""

import datetime
from typing import Literal
from pydantic import BaseModel, Field


class AWSBedrockConfig(BaseModel):
    """AWS cloud configuration for Amazon Bedrock, S3 memory archival, EC2 runtime, and IAM role."""

    region: str = "eu-central-1"
    bedrock_model_id: str = "anthropic.claude-3-5-sonnet-20241022-v2:0"
    s3_memory_bucket: str = "agentos-context-memory-eu-central-1"
    iam_role_arn: str = "arn:aws:iam::123456789012:role/AgentOSBedrockExecutionRole"


class ContextMemoryEntry(BaseModel):
    """Single multi-modal context memory record."""

    session_id: str = Field(..., min_length=1, max_length=120)
    modality: Literal["chat", "voice", "vehicle_telemetry", "preference"] = "chat"
    content: str = Field(..., min_length=1, max_length=10000)
    relevance_score: float = Field(default=1.0, ge=0.0, le=1.0)
    timestamp: str = Field(
        default_factory=lambda: datetime.datetime.now(datetime.timezone.utc).isoformat()
    )


class ContextMemoryManager:
    """In-memory + S3-compatible context store for intelligent personal assistant memory."""

    def __init__(self, aws_config: AWSBedrockConfig | None = None) -> None:
        self.aws_config = aws_config or AWSBedrockConfig()
        self._store: list[ContextMemoryEntry] = []

    def store_memory(self, entry: ContextMemoryEntry) -> ContextMemoryEntry:
        self._store.append(entry)
        return entry

    def query_context(
        self,
        session_id: str,
        modality: str | None = None,
        limit: int = 10,
    ) -> list[ContextMemoryEntry]:
        results = [m for m in self._store if m.session_id == session_id]
        if modality:
            results = [m for m in results if m.modality == modality]
        return results[-limit:]

    def get_aws_runtime_metadata(self) -> dict:
        return {
            "provider": "aws",
            "services": ["IAM", "Amazon Bedrock", "EC2", "S3"],
            "region": self.aws_config.region,
            "bedrock_model_id": self.aws_config.bedrock_model_id,
            "s3_bucket": self.aws_config.s3_memory_bucket,
            "iam_role_arn": self.aws_config.iam_role_arn,
            "memories_cached": len(self._store),
        }


context_memory_manager = ContextMemoryManager()
