import json

from agentmem.config import ENTITY_EXTRACT_HINT_SEARCH_LIMIT
from agentmem.models.extraction import CarryOverEntity
from agentmem.models.search import (
    EntityHit,
    EntitySummary,
)
from agentmem.pipeline.entity_extract_hint import build_entity_extract_carry_over_hint
from agentmem.pipeline.prompts.entity_extract import build_entity_extract_messages
from agentmem.pipeline.short_id import build_carry_over_id_mapper


def _hit(
    uuid: str,
    name: str,
    *,
    qualifier: str = "",
    summary: str = "",
) -> EntityHit:
    return EntityHit(
        entity=EntitySummary(
            uuid=uuid,
            canonical_name=name,
            qualifier=qualifier,
            summary=summary,
            entity_type=None,
        ),
        score=1.0,
        matched_via=["fts"],
    )


def test_merge_prev_chunk_entities_only():
    prev = [
        CarryOverEntity(
            uuid="aaa-1111-0000-4000-8000-000000000001",
            name="A",
            qualifier="Prev qualifier.",
            summary="prev",
        ),
    ]
    hint = build_entity_extract_carry_over_hint(prev, [])
    assert hint == prev


def test_merge_search_hits_only():
    hits = [
        _hit(
            "ccc-3333-0000-4000-8000-000000000003",
            "NVIDIA Inception",
            qualifier="graph",
            summary="ignored",
        )
    ]
    hint = build_entity_extract_carry_over_hint([], hits)
    assert len(hint) == 1
    assert hint[0].uuid == hits[0].entity.uuid
    assert hint[0].name == "NVIDIA Inception"
    assert hint[0].qualifier == "graph"
    assert hint[0].summary == "ignored"


def test_merge_prev_then_search_preserves_order():
    prev = [
        CarryOverEntity(
            uuid="aaa-1111-0000-4000-8000-000000000001",
            name="Neoncorte Bio",
            qualifier="Biotech company.",
            summary="prev",
        ),
    ]
    hits = [
        _hit("bbb-2222-0000-4000-8000-000000000002", "Nikolay Russkikh", qualifier="graph n"),
        _hit("ccc-3333-0000-4000-8000-000000000003", "NVIDIA Inception"),
    ]
    hint = build_entity_extract_carry_over_hint(prev, hits)
    assert [entity.name for entity in hint] == [
        "Neoncorte Bio",
        "Nikolay Russkikh",
        "NVIDIA Inception",
    ]


def test_merge_dedupe_uuid_prefers_prev_name_qualifier_and_summary():
    prev = [
        CarryOverEntity(
            uuid="aaa-1111-0000-4000-8000-000000000001",
            name="Neoncorte Bio",
            qualifier="from prev",
            summary="from prev",
        ),
    ]
    hits = [
        _hit(
            "aaa-1111-0000-4000-8000-000000000001",
            "Neoncorte Bio Graph",
            qualifier="graph qualifier",
            summary="graph summary",
        ),
        _hit("ccc-3333-0000-4000-8000-000000000003", "NVIDIA Inception"),
    ]
    hint = build_entity_extract_carry_over_hint(prev, hits)
    assert len(hint) == 2
    assert hint[0].summary == "from prev"
    assert hint[0].qualifier == "from prev"
    assert hint[0].name == "Neoncorte Bio"
    assert hint[1].name == "NVIDIA Inception"


def test_merge_does_not_cap_prev_chunk_entities():
    prev = [
        CarryOverEntity(
            uuid=f"{index:08x}-0000-4000-8000-{index:012x}",
            name=f"Entity {index}",
            qualifier=f"Qualifier {index}.",
            summary=f"Summary {index}.",
        )
        for index in range(15)
    ]
    hits = [
        _hit(
            f"{100 + index:08x}-0000-4000-8000-{100 + index:012x}", f"Search {index}", qualifier=""
        )
        for index in range(10)
    ]
    hint = build_entity_extract_carry_over_hint(prev, hits)
    assert len(hint) == 25


def test_search_limit_constant():
    assert ENTITY_EXTRACT_HINT_SEARCH_LIMIT == 10


def test_prompt_includes_search_hint_qualifier_not_summary():
    hits = [
        _hit("ccc-3333-0000-4000-8000-000000000003", "NVIDIA Inception", qualifier="accelerator")
    ]
    graph_similar = build_entity_extract_carry_over_hint([], hits)
    id_mapper = build_carry_over_id_mapper(graph_similar)
    messages = build_entity_extract_messages(
        "NVIDIA Inception supports startups.",
        prev_chunk_entities=[],
        graph_similar_entities=graph_similar,
        id_mapper=id_mapper,
    )
    user = messages[1].content
    assert "NVIDIA Inception" in user
    assert id_mapper.to_prompt_id(hits[0].entity.uuid) in user
    assert "accelerator" in user
    assert "Reference list (previous chunk):" not in user
    assert "Reference list (similar entities from graph):" in user
    graph_block = user.split("Reference list (similar entities from graph):\n", maxsplit=1)[1]
    graph_block = graph_block.split("\n\nCurrent chunk text:\n", maxsplit=1)[0]
    payload = json.loads(graph_block.strip())
    assert payload[0]["qualifier"] == "accelerator"
    assert "summary" not in payload[0]


def test_prompt_omits_empty_reference_sections():
    prev = [
        CarryOverEntity(
            uuid="aaa-1111-0000-4000-8000-000000000001",
            name="Neoncorte Bio",
            qualifier="Biotech company.",
            summary="prev",
        ),
    ]
    id_mapper = build_carry_over_id_mapper(prev)
    messages = build_entity_extract_messages(
        "Neoncorte Bio expanded its team.",
        prev_chunk_entities=prev,
        graph_similar_entities=[],
        id_mapper=id_mapper,
    )
    user = messages[1].content
    assert "Reference list (previous chunk):" in user
    assert "Reference list (similar entities from graph):" not in user
