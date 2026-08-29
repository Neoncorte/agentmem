"""End-to-end tests for the agentmem MCP server.

Flow:
1. ``seeded_kb_ids`` ingests ``tests/fixtures/documents/e2e_corpus.md`` via
   ``KnowledgeBase.add_document`` (same Neo4j as the MCP server).
2. ``mcp_server_process`` starts the MCP HTTP server against that Neo4j instance.
3. Tests call MCP tools over HTTP and assert on Markdown responses.
"""

from __future__ import annotations

import pytest
from fastmcp import Client

from mcp_e2e_support import E2E_DOCUMENT_TITLE


def _tool_text(result) -> str:
    if not result.content:
        return ""
    block = result.content[0]
    return getattr(block, "text", str(block))


@pytest.mark.integration
async def test_mcp_tool_error_on_not_found(mcp_server_process, tenant_id):
    url, _proc = mcp_server_process

    async with Client(url) as client:
        result = await client.call_tool(
            "kb_get_entity",
            {
                "entity_id": "00000000-0000-4000-8000-000000000001",
                "tenant_id": tenant_id,
            },
            raise_on_error=False,
        )

    assert result.is_error is True
    assert "not found" in _tool_text(result).lower()


@pytest.mark.integration
async def test_mcp_rejects_cross_tenant_override_when_locked(
    mcp_server_locked_to_tenant,
    seeded_kb_ids,
    tenant_id,
):
    url, _proc = mcp_server_locked_to_tenant
    ids = seeded_kb_ids
    other_tenant = f"{tenant_id}-other"

    async with Client(url) as client:
        locked_result = await client.call_tool(
            "kb_get_entity",
            {"entity_id": ids["entity_uuid"], "tenant_id": other_tenant},
            raise_on_error=False,
        )
        allowed_result = await client.call_tool(
            "kb_get_entity",
            {"entity_id": ids["entity_uuid"]},
        )

    assert locked_result.is_error is True
    assert "tenant_id override is not allowed" in _tool_text(locked_result)
    assert allowed_result.is_error is False
    assert "Lignum Inc." in _tool_text(allowed_result)


@pytest.mark.integration
async def test_mcp_cross_tenant_read_without_lock_is_not_found(
    mcp_server_process,
    seeded_kb_ids,
    tenant_id,
):
    url, _proc = mcp_server_process
    other_tenant = f"{tenant_id}-other"

    async with Client(url) as client:
        result = await client.call_tool(
            "kb_get_entity",
            {
                "entity_id": seeded_kb_ids["entity_uuid"],
                "tenant_id": other_tenant,
            },
            raise_on_error=False,
        )

    assert result.is_error is True
    assert "not found" in _tool_text(result).lower()


@pytest.mark.integration
async def test_mcp_lists_core_tools(mcp_server_process):
    url, _proc = mcp_server_process
    async with Client(url) as client:
        tools = await client.list_tools()
        names = {tool.name for tool in tools}

    assert "kb_search" in names
    assert "kb_get_entity" in names
    assert "kb_get_fact" in names
    assert "kb_get_chunk" in names
    assert "kb_get_document" in names
    assert "kb_add_document" not in names


@pytest.mark.integration
async def test_mcp_search_and_read_tools(mcp_server_process, seeded_kb_ids, tenant_id):
    url, _proc = mcp_server_process
    ids = seeded_kb_ids
    assert ids["entity_uuid"] is not None
    assert ids["fact_uuid"] is not None
    assert ids["chunk_uuid"] is not None

    async with Client(url) as client:
        search_result = await client.call_tool(
            "kb_search",
            {
                "search_string": ids["search_query"],
                "tenant_id": tenant_id,
                "scope": ["chunks"],
                "topN": 5,
            },
        )
        search_text = _tool_text(search_result)
        assert "Lignum" in search_text
        assert ids["chunk_uuid"] in search_text

        entity_result = await client.call_tool(
            "kb_get_entity",
            {"entity_id": ids["entity_uuid"], "tenant_id": tenant_id},
        )
        entity_text = _tool_text(entity_result)
        assert "Lignum Inc." in entity_text

        fact_result = await client.call_tool(
            "kb_get_fact",
            {"fact_id": ids["fact_uuid"], "tenant_id": tenant_id},
        )
        fact_text = _tool_text(fact_result)
        assert ids["chunk_uuid"] in fact_text

        chunk_result = await client.call_tool(
            "kb_get_chunk",
            {"chunk_id": ids["chunk_uuid"], "tenant_id": tenant_id},
        )
        chunk_text = _tool_text(chunk_result)
        assert ids["document_uuid"] in chunk_text

        document_result = await client.call_tool(
            "kb_get_document",
            {"document_id": ids["document_uuid"], "tenant_id": tenant_id},
        )
        document_text = _tool_text(document_result)
        assert E2E_DOCUMENT_TITLE in document_text
        assert "Lignum Inc." in document_text
