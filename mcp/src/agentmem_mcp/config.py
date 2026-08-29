"""Environment-backed configuration for the agentmem MCP server."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

DEFAULT_NEO4J_URI = "bolt://localhost:7687"
DEFAULT_NEO4J_USER = "neo4j"
DEFAULT_NEO4J_PASSWORD = "password"
DEFAULT_TENANT_ID = "default"
DEFAULT_OPENAI_BASE_URL = "https://openrouter.ai/api/v1"
DEFAULT_EMBEDDING_DIMENSIONS = 1536
DEFAULT_SEARCH_TOP_N = 5
MAX_SEARCH_TOP_N = 50
DEFAULT_MCP_HOST = "0.0.0.0"
DEFAULT_MCP_PORT = 8000
DEFAULT_LOCK_TENANT = True


def _env_bool(name: str, *, default: bool = False) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _env_int(name: str, *, default: int) -> int:
    raw = os.environ.get(name)
    if raw is None or not raw.strip():
        return default
    return int(raw)


@dataclass(frozen=True, slots=True)
class Settings:
    neo4j_uri: str
    neo4j_user: str
    neo4j_password: str
    tenant_id: str
    embedding_dimensions: int
    enable_ingest: bool
    openai_api_key: str
    openai_base_url: str | None
    llm_model: str
    small_llm_model: str
    embedding_model: str
    mcp_host: str
    mcp_port: int
    lock_tenant: bool

    @classmethod
    def from_env(cls) -> Settings:
        repo_root = Path(__file__).resolve().parents[3]
        load_dotenv(repo_root / ".env")

        api_key = os.environ.get("OPENAI_API_KEY", "").strip()
        if not api_key:
            raise ValueError("OPENAI_API_KEY is required")

        return cls(
            neo4j_uri=os.environ.get("NEO4J_URI", DEFAULT_NEO4J_URI),
            neo4j_user=os.environ.get("NEO4J_USER", DEFAULT_NEO4J_USER),
            neo4j_password=os.environ.get("NEO4J_PASSWORD", DEFAULT_NEO4J_PASSWORD),
            tenant_id=os.environ.get("AGENTMEM_TENANT_ID", DEFAULT_TENANT_ID),
            embedding_dimensions=_env_int(
                "AGENTMEM_EMBEDDING_DIMENSIONS",
                default=DEFAULT_EMBEDDING_DIMENSIONS,
            ),
            enable_ingest=_env_bool("AGENTMEM_MCP_ENABLE_INGEST", default=False),
            openai_api_key=api_key,
            openai_base_url=os.environ.get("OPENAI_BASE_URL", DEFAULT_OPENAI_BASE_URL),
            llm_model=os.environ.get("OPENAI_MODEL", "xiaomi/mimo-v2.5-pro"),
            small_llm_model=os.environ.get("OPENAI_SMALL_LLM_MODEL", "openai/gpt-oss-120b:nitro"),
            embedding_model=os.environ.get("OPENAI_EMBEDDING_MODEL", "qwen/qwen3-embedding-4b"),
            mcp_host=os.environ.get("AGENTMEM_MCP_HOST", DEFAULT_MCP_HOST),
            mcp_port=_env_int("AGENTMEM_MCP_PORT", default=DEFAULT_MCP_PORT),
            lock_tenant=_env_bool(
                "AGENTMEM_MCP_LOCK_TENANT",
                default=DEFAULT_LOCK_TENANT,
            ),
        )
