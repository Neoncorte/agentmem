"""MCP tool implementations backed by KnowledgeBase."""

from __future__ import annotations

from typing import Literal

from agentmem.models.enums import ContentType, SourceType
from agentmem.models.ingest import IngestReport
from agentmem.models.search import SearchScope
from agentmem.search.scope import resolve_search_scope as resolve_kb_search_scope
from agentmem_mcp.config import MAX_SEARCH_TOP_N
from agentmem_mcp.formatters import (
    format_chunk_detail,
    format_document_detail,
    format_entity_summary,
    format_fact_detail,
    format_search_results_markdown,
)
from agentmem_mcp.runtime import KbRuntime, resolve_tenant_id

SearchScopeParam = Literal["entities", "facts", "chunks"]
MCP_DEFAULT_SEARCH_SCOPE: list[SearchScope] = ["entities", "facts"]


def _clamp_top_n(top_n: int | None) -> int:
    if top_n is None:
        return 5
    return max(1, min(top_n, MAX_SEARCH_TOP_N))


async def kb_search(
    runtime: KbRuntime,
    *,
    search_string: str,
    tenant_id: str | None = None,
    scope: list[SearchScopeParam] | None = None,
    topN: int | None = None,
) -> str:
    resolved_tenant = resolve_tenant_id(runtime.settings, tenant_id)
    resolved_scope = resolve_kb_search_scope(scope or MCP_DEFAULT_SEARCH_SCOPE)
    limit = _clamp_top_n(topN)
    results = await runtime.kb.search(
        search_string,
        tenant_id=resolved_tenant,
        limit=limit,
        search_scope=resolved_scope,
    )
    return format_search_results_markdown(results)


async def kb_get_entity(
    runtime: KbRuntime,
    *,
    entity_id: str,
    tenant_id: str | None = None,
) -> str:
    resolved_tenant = resolve_tenant_id(runtime.settings, tenant_id)
    entity = await runtime.kb.get_entity(resolved_tenant, entity_id)
    return format_entity_summary(entity)


async def kb_get_fact(
    runtime: KbRuntime,
    *,
    fact_id: str,
    tenant_id: str | None = None,
) -> str:
    resolved_tenant = resolve_tenant_id(runtime.settings, tenant_id)
    fact = await runtime.kb.get_fact(resolved_tenant, fact_id)
    return format_fact_detail(fact)


async def kb_get_chunk(
    runtime: KbRuntime,
    *,
    chunk_id: str,
    tenant_id: str | None = None,
) -> str:
    resolved_tenant = resolve_tenant_id(runtime.settings, tenant_id)
    chunk = await runtime.kb.get_chunk(resolved_tenant, chunk_id)
    return format_chunk_detail(chunk)


async def kb_get_document(
    runtime: KbRuntime,
    *,
    document_id: str,
    tenant_id: str | None = None,
) -> str:
    resolved_tenant = resolve_tenant_id(runtime.settings, tenant_id)
    document = await runtime.kb.get_document(resolved_tenant, document_id)
    return format_document_detail(document)


def _format_ingest_report(report: IngestReport) -> str:
    lines = [
        "# Document ingested",
        "",
        f"- **document_uuid:** `{report.document_uuid}`",
        f"- **entities_created:** {report.entities_created}",
        f"- **entities_merged:** {report.entities_merged}",
        f"- **facts_created:** {report.facts_created}",
        f"- **facts_merged:** {report.facts_merged}",
        f"- **facts_rejected:** {report.facts_rejected}",
        f"- **processing_time_ms:** {report.processing_time_ms:.0f}",
    ]
    if report.warnings:
        lines.extend(["", "## Warnings", ""])
        for warning in report.warnings:
            lines.append(f"- {warning}")
    return "\n".join(lines)


async def kb_add_document(
    runtime: KbRuntime,
    *,
    content: str,
    tenant_id: str | None = None,
    title: str | None = None,
    content_type: ContentType | str = ContentType.MARKDOWN,
    source_type: SourceType | str = SourceType.FILE,
    source_actor: str | None = None,
) -> str:
    resolved_tenant = resolve_tenant_id(runtime.settings, tenant_id)
    report = await runtime.kb.add_document(
        content,
        tenant_id=resolved_tenant,
        content_type=content_type,
        source_type=source_type,
        source_actor=source_actor,
        title=title,
    )
    return _format_ingest_report(report)
