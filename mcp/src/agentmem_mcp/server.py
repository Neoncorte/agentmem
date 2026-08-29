"""FastMCP server entry point for agentmem."""

from __future__ import annotations

import argparse
import logging
import sys
from typing import Literal

from fastmcp import Context, FastMCP
from fastmcp.server.lifespan import lifespan

from agentmem.models.enums import ContentType, SourceType
from agentmem_mcp.config import Settings
from agentmem_mcp.runtime import KbRuntime, create_runtime
from agentmem_mcp.tools import (
    SearchScopeParam,
    kb_add_document,
    kb_get_chunk,
    kb_get_document,
    kb_get_entity,
    kb_get_fact,
    kb_search,
)

logger = logging.getLogger(__name__)


def _runtime_from_context(ctx: Context) -> KbRuntime:
    runtime = ctx.lifespan_context.get("runtime")
    if runtime is None:
        raise RuntimeError("Knowledge base runtime is not initialized")
    return runtime


def build_server(settings: Settings) -> FastMCP:
    @lifespan
    async def app_lifespan(server: FastMCP):
        logger.info(
            "Starting agentmem MCP server (tenant=%s, ingest=%s)",
            settings.tenant_id,
            settings.enable_ingest,
        )
        runtime = await create_runtime(settings)
        try:
            yield {"runtime": runtime}
        finally:
            logger.info("Shutting down agentmem MCP server")
            await runtime.close()

    mcp = FastMCP("agentmem", lifespan=app_lifespan)

    @mcp.tool(
        name="kb_search",
        description=(
            "Search the workspace knowledge base for relevant entities, facts, "
            "and optionally chunks. Returns Markdown with UUIDs for follow-up "
            "kb_get_entity, kb_get_fact, kb_get_chunk, or kb_get_document calls."
        ),
    )
    async def kb_search_tool(
        search_string: str,
        ctx: Context,
        tenant_id: str | None = None,
        scope: list[SearchScopeParam] | None = None,
        topN: int | None = None,
    ) -> str:
        """Natural-language search over entities, facts, and optional chunks."""
        return await kb_search(
            _runtime_from_context(ctx),
            search_string=search_string,
            tenant_id=tenant_id,
            scope=scope,
            topN=topN,
        )

    @mcp.tool(
        name="kb_get_entity",
        description=(
            "Load a knowledge-base entity by UUID, including its summary, aliases, "
            "and related facts. Use after kb_search when you need full entity details."
        ),
    )
    async def kb_get_entity_tool(
        entity_id: str,
        ctx: Context,
        tenant_id: str | None = None,
    ) -> str:
        """Load an entity and its related facts by UUID."""
        return await kb_get_entity(
            _runtime_from_context(ctx),
            entity_id=entity_id,
            tenant_id=tenant_id,
        )

    @mcp.tool(
        name="kb_get_fact",
        description=(
            "Load a knowledge-base fact by UUID, including endpoints and source "
            "citations. Use after kb_search when you need full fact provenance."
        ),
    )
    async def kb_get_fact_tool(
        fact_id: str,
        ctx: Context,
        tenant_id: str | None = None,
    ) -> str:
        """Load a fact and its provenance by UUID."""
        return await kb_get_fact(
            _runtime_from_context(ctx),
            fact_id=fact_id,
            tenant_id=tenant_id,
        )

    @mcp.tool(
        name="kb_get_chunk",
        description=(
            "Load a knowledge-base chunk by UUID, including full source text and "
            "document context. Use when you need the original passage behind a fact."
        ),
    )
    async def kb_get_chunk_tool(
        chunk_id: str,
        ctx: Context,
        tenant_id: str | None = None,
    ) -> str:
        """Load a chunk and its document context by UUID."""
        return await kb_get_chunk(
            _runtime_from_context(ctx),
            chunk_id=chunk_id,
            tenant_id=tenant_id,
        )

    @mcp.tool(
        name="kb_get_document",
        description=(
            "Load a knowledge-base document by UUID, including metadata and the "
            "full concatenated document body."
        ),
    )
    async def kb_get_document_tool(
        document_id: str,
        ctx: Context,
        tenant_id: str | None = None,
    ) -> str:
        """Load a document and its full content by UUID."""
        return await kb_get_document(
            _runtime_from_context(ctx),
            document_id=document_id,
            tenant_id=tenant_id,
        )

    if settings.enable_ingest:

        @mcp.tool(
            name="kb_add_document",
            description=(
                "Ingest a document into the knowledge base. Extracts entities and facts "
                "from Markdown or JSON-as-text content. Requires ingest to be enabled "
                "on the MCP server."
            ),
        )
        async def kb_add_document_tool(
            content: str,
            ctx: Context,
            tenant_id: str | None = None,
            title: str | None = None,
            content_type: ContentType | str = ContentType.MARKDOWN,
            source_type: SourceType | str = SourceType.FILE,
            source_actor: str | None = None,
        ) -> str:
            """Ingest document content into the tenant-scoped knowledge base."""
            return await kb_add_document(
                _runtime_from_context(ctx),
                content=content,
                tenant_id=tenant_id,
                title=title,
                content_type=content_type,
                source_type=source_type,
                source_actor=source_actor,
            )

    return mcp


def _configure_logging() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run the agentmem MCP server.")
    parser.add_argument(
        "--transport",
        choices=["stdio", "http"],
        default="stdio",
        help="MCP transport (default: stdio for IDE clients)",
    )
    parser.add_argument(
        "--host",
        default=None,
        help="HTTP bind host (default: AGENTMEM_MCP_HOST or 0.0.0.0)",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=None,
        help="HTTP bind port (default: AGENTMEM_MCP_PORT or 8000)",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    _configure_logging()
    args = _parse_args(argv)

    try:
        settings = Settings.from_env()
    except ValueError as exc:
        logger.error("%s", exc)
        return 1

    mcp = build_server(settings)
    transport: Literal["stdio", "http"] = args.transport

    if transport == "http":
        host = args.host or settings.mcp_host
        port = args.port or settings.mcp_port
        mcp.run(transport="http", host=host, port=port)
    else:
        mcp.run(transport="stdio")

    return 0


if __name__ == "__main__":
    sys.exit(main())
