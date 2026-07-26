"""Shared helpers for integration and replay tests."""

import yaml
from agentmem.clients.protocols import (
    EmbedderClient,
    LLMClient,
)
from agentmem.graph.driver import GraphSessionFactory
from agentmem.models.extraction import (
    CarryOverEntity,
    EntityClassifyResult,
    EntityExtractResult,
)
from agentmem.pipeline.classify_entities import classify_entities_from_chunk
from agentmem.pipeline.extract_entities import extract_entities_from_chunk
from agentmem.pipeline.target_entity_set import resolve_extract_entities
from datetime import (
    UTC,
    datetime,
)
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock

_STUB_GRAPH = AsyncMock()

FIXTURES_ROOT = Path(__file__).resolve().parent / "fixtures"
DOCUMENTS_DIR = FIXTURES_ROOT / "documents"
EXPECTED_DIR = FIXTURES_ROOT / "expected"

# Fixed reference time keeps LLM replay fingerprints stable across runs.
REFERENCE_TIME = datetime(2025, 6, 1, 12, 0, 0, tzinfo=UTC)

# Models/dimensions for record/replay fixture fingerprints. Must match committed
# fixtures and .env.example; CI has no .env and uses these defaults via conftest.
REPLAY_LLM_MODEL = "xiaomi/mimo-v2.5-pro"
REPLAY_LLM_MODEL_PROVIDER = {
    "order": ["xiaomi/fp8"],
    "allow_fallbacks": True,
}
REPLAY_SMALL_LLM_MODEL_PROVIDER = None
REPLAY_EMBEDDING_MODEL = "qwen/qwen3-embedding-8b"
REPLAY_EMBEDDING_DIMENSIONS = 4096

# Carry-over after chunk 0 of multi_section_long.md (integration UUID sequence).
MULTI_SECTION_CARRY_OVER_ENTITIES = [
    CarryOverEntity(
        uuid="00000004-0000-4000-8000-000000000004",
        name="Acme Corp",
        qualifier="Global company operating in multiple regions and product lines.",
        summary=(
            "Acme Corp operates in multiple regions and product lines, "
            "including North America."
        ),
    ),
    CarryOverEntity(
        uuid="00000005-0000-4000-8000-000000000005",
        name="North America Operations",
        qualifier="Regional operations unit covering North America.",
        summary="North America Operations is a region covered in the Acme Corp annual report.",
    ),
    CarryOverEntity(
        uuid="00000006-0000-4000-8000-000000000006",
        name="Acme Corp Annual Report",
        qualifier="Annual report documenting Acme Corp regional operations.",
        summary=(
            "The Acme Corp Annual Report documents operations in regions like North America."
        ),
    ),
]


def load_document(name: str) -> str:
    return (DOCUMENTS_DIR / name).read_text(encoding="utf-8")


def build_fact_extract_entity_context(
        *,
        extract_result: EntityExtractResult | None = None,
        prev_chunk_entities: list[CarryOverEntity] | None = None,
) -> dict[str, Any]:
    prev_chunk_entities = prev_chunk_entities or []
    if extract_result is None:
        return {
            "prev_chunk_entities": prev_chunk_entities,
            "graph_similar_entities": [],
            "extract_unchanged_uuids": frozenset(),
        }
    prev_uuids = {entity.uuid for entity in prev_chunk_entities}
    return {
        "prev_chunk_entities": prev_chunk_entities,
        "graph_similar_entities": [
            entity
            for entity in extract_result.carry_over_hint
            if entity.uuid not in prev_uuids
        ],
        "extract_unchanged_uuids": frozenset(
            change.uuid
            for change in extract_result.changes
            if change.action == "unchanged" and change.uuid is not None
        ),
    }


async def extract_entities_replay(
        *,
        replay_llm: LLMClient,
        replay_embedder: EmbedderClient,
        chunk_text: str,
        prev_chunk_entities: list[CarryOverEntity] | None = None,
        session=None,
        tenant_id: str = "tenant-replay-extract",
) -> EntityExtractResult:
    return await extract_entities_from_chunk(
        session=session,
        graph=_STUB_GRAPH,
        llm_client=replay_llm,
        embedder_client=replay_embedder,
        tenant_id=tenant_id,
        chunk_text=chunk_text,
        prev_chunk_entities=prev_chunk_entities or [],
    )


async def classify_entities_replay(
        *,
        replay_llm: LLMClient,
        replay_embedder: EmbedderClient,
        extract_result: EntityExtractResult,
        session=None,
        tenant_id: str = "tenant-replay-classify",
) -> EntityClassifyResult:
    resolved_extract, extract_persist_updates, resolve_warnings = resolve_extract_entities(
        extract_result.changes,
        extract_result.carry_over_hint,
    )
    insert_changes = [change for change in extract_result.changes if change.action == "insert"]
    result = await classify_entities_from_chunk(
        session=session,
        graph=_STUB_GRAPH,
        llm_client=replay_llm,
        embedder_client=replay_embedder,
        tenant_id=tenant_id,
        insert_changes=insert_changes,
        resolved_extract=resolved_extract,
        extract_persist_updates=extract_persist_updates,
    )
    if resolve_warnings:
        result.warnings.extend(resolve_warnings)
    return result


def load_expected(name: str) -> dict[str, Any]:
    path = EXPECTED_DIR / name
    return yaml.safe_load(path.read_text(encoding="utf-8"))


async def count_nodes(graph: GraphSessionFactory, tenant_id: str, label: str) -> int:
    async with graph.session() as session:
        result = await session.run(
            f"MATCH (n:{label} {{tenant_id: $tenant_id}}) RETURN count(n) AS c",
            tenant_id=tenant_id,
        )
        record = await result.single()
        return int(record["c"])


async def count_relationships(
        graph: GraphSessionFactory,
        tenant_id: str,
        rel_type: str,
) -> int:
    async with graph.session() as session:
        if rel_type == "MENTIONS":
            result = await session.run(
                """
                MATCH (c:Chunk {tenant_id: $tenant_id})-[m:MENTIONS]->(:Entity)
                RETURN count(m) AS c
                """,
                tenant_id=tenant_id,
            )
        else:
            result = await session.run(
                f"""
                MATCH ()-[r:{rel_type} {{tenant_id: $tenant_id}}]->()
                RETURN count(r) AS c
                """,
                tenant_id=tenant_id,
            )
        record = await result.single()
        return int(record["c"])


async def list_entity_names(graph: GraphSessionFactory, tenant_id: str) -> list[str]:
    async with graph.session() as session:
        result = await session.run(
            """
            MATCH (e:Entity {tenant_id: $tenant_id})
            RETURN e.canonical_name AS name
            ORDER BY name
            """,
            tenant_id=tenant_id,
        )
        records = await result.data()
        return [record["name"] for record in records]


async def document_exists(graph: GraphSessionFactory, tenant_id: str, document_uuid: str) -> bool:
    async with graph.session() as session:
        result = await session.run(
            """
            MATCH (d:Document {uuid: $uuid, tenant_id: $tenant_id})
            RETURN count(d) AS c
            """,
            uuid=document_uuid,
            tenant_id=tenant_id,
        )
        record = await result.single()
        return int(record["c"]) > 0


async def list_facts_for_tenant(graph: GraphSessionFactory, tenant_id: str) -> list[dict[str, Any]]:
    async with graph.session() as session:
        result = await session.run(
            """
            MATCH (s:Entity {tenant_id: $tenant_id})-[r:RELATES_TO {tenant_id: $tenant_id}]->(t:Entity)
            RETURN r.uuid AS uuid,
                   r.fact AS fact,
                   r.predicate AS predicate,
                   r.source_chunk_uuids AS source_chunk_uuids,
                   s.canonical_name AS source_name,
                   t.canonical_name AS target_name
            ORDER BY r.uuid
            """,
            tenant_id=tenant_id,
        )
        return await result.data()


async def find_fact_by_endpoints(
        graph: GraphSessionFactory,
        tenant_id: str,
        *,
        source_name: str,
        target_name: str,
        predicate: str,
) -> dict[str, Any] | None:
    for fact in await list_facts_for_tenant(graph, tenant_id):
        if (
                fact["source_name"] == source_name
                and fact["target_name"] == target_name
                and fact["predicate"] == predicate
        ):
            return fact
    return None


async def chunk_mention_entity_uuids(
        graph: GraphSessionFactory,
        tenant_id: str,
        chunk_uuid: str,
) -> list[str]:
    async with graph.session() as session:
        result = await session.run(
            """
            MATCH (c:Chunk {uuid: $chunk_uuid, tenant_id: $tenant_id})-[:MENTIONS]->(e:Entity)
            RETURN e.uuid AS uuid
            ORDER BY e.uuid
            """,
            chunk_uuid=chunk_uuid,
            tenant_id=tenant_id,
        )
        records = await result.data()
        return [record["uuid"] for record in records]


async def get_document_promoted_metadata(
        graph: GraphSessionFactory,
        tenant_id: str,
        document_uuid: str,
        key: str,
) -> object | None:
    async with graph.session() as session:
        result = await session.run(
            f"""
            MATCH (d:Document {{uuid: $uuid, tenant_id: $tenant_id}})
            RETURN d.metadata_{key} AS value
            """,
            uuid=document_uuid,
            tenant_id=tenant_id,
        )
        record = await result.single()
        return None if record is None else record["value"]
