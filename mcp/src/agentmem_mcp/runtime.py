"""KnowledgeBase lifecycle helpers for the MCP server."""

from __future__ import annotations

import os
from dataclasses import dataclass

from neo4j import AsyncDriver, AsyncGraphDatabase

from agentmem import KnowledgeBase, create_knowledge_base
from agentmem.clients.openai_embedder import OpenAIEmbedderClient
from agentmem.clients.openai_llm import OpenAIJsonObjectClient
from agentmem.clients.protocols import EmbedderClient, LLMClient
from agentmem.models.errors import AgentMemValidationError
from agentmem_mcp.config import Settings


@dataclass(slots=True)
class KbRuntime:
    settings: Settings
    driver: AsyncDriver
    kb: KnowledgeBase

    async def close(self) -> None:
        await self.driver.close()


def _replay_mode() -> bool:
    return os.environ.get("AGENTMEM_FIXTURE_MODE", "live").strip().lower() == "replay"


def _build_llm_client(settings: Settings) -> LLMClient:
    live = OpenAIJsonObjectClient(
        api_key=settings.openai_api_key,
        base_url=settings.openai_base_url,
        model=settings.llm_model,
        small_llm_model=settings.small_llm_model,
    )
    if not _replay_mode():
        return live

    from tests.helpers import (
        REPLAY_LLM_MODEL,
        REPLAY_LLM_MODEL_PROVIDER,
        REPLAY_SMALL_LLM_MODEL_PROVIDER,
    )
    from tests.testutils.replay_llm import ReplayLLMClient

    replay_live = OpenAIJsonObjectClient(
        api_key=settings.openai_api_key,
        base_url=settings.openai_base_url,
        model=REPLAY_LLM_MODEL,
        small_llm_model=REPLAY_LLM_MODEL,
        model_provider=REPLAY_LLM_MODEL_PROVIDER,
        small_llm_model_provider=REPLAY_SMALL_LLM_MODEL_PROVIDER,
    )
    return ReplayLLMClient(
        replay_live,
        model=REPLAY_LLM_MODEL,
        small_llm_model=REPLAY_LLM_MODEL,
    )


def _build_embedder_client(settings: Settings) -> EmbedderClient:
    live = OpenAIEmbedderClient(
        api_key=settings.openai_api_key,
        base_url=settings.openai_base_url,
        embedding_model=settings.embedding_model,
        embedding_dimensions=settings.embedding_dimensions,
    )
    if not _replay_mode():
        return live

    from tests.helpers import (
        REPLAY_EMBEDDING_DIMENSIONS,
        REPLAY_EMBEDDING_MODEL,
        REPLAY_EMBEDDING_MODEL_PROVIDER,
    )
    from tests.testutils.replay_embedder import ReplayEmbedderClient

    replay_live = OpenAIEmbedderClient(
        api_key=settings.openai_api_key,
        base_url=settings.openai_base_url,
        embedding_model=REPLAY_EMBEDDING_MODEL,
        embedding_dimensions=REPLAY_EMBEDDING_DIMENSIONS,
        embedding_model_provider=REPLAY_EMBEDDING_MODEL_PROVIDER,
    )
    return ReplayEmbedderClient(replay_live, embedding_model=REPLAY_EMBEDDING_MODEL)


async def create_runtime(settings: Settings) -> KbRuntime:
    llm_client = _build_llm_client(settings)
    embedder_client = _build_embedder_client(settings)
    driver = AsyncGraphDatabase.driver(
        settings.neo4j_uri,
        auth=(settings.neo4j_user, settings.neo4j_password),
    )
    await driver.verify_connectivity()
    kb = await create_knowledge_base(
        driver=driver,
        llm_client=llm_client,
        embedder_client=embedder_client,
        embedding_dimensions=settings.embedding_dimensions,
    )
    return KbRuntime(settings=settings, driver=driver, kb=kb)


def resolve_tenant_id(settings: Settings, tenant_id: str | None) -> str:
    configured = settings.tenant_id
    if tenant_id is not None and tenant_id.strip():
        requested = tenant_id.strip()
        if settings.lock_tenant and requested != configured:
            raise AgentMemValidationError(
                "tenant_id override is not allowed when AGENTMEM_MCP_LOCK_TENANT is enabled "
                f"(configured tenant: {configured!r})"
            )
        return requested
    return configured
