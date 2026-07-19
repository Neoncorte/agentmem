import json

from agentmem.models.extraction import (
    CarryOverEntity,
    CarryOverFact,
)
from agentmem.pipeline.prompts.chunk_text import format_current_chunk_text_block
from agentmem.pipeline.prompts.entity_extract import build_entity_extract_messages
from agentmem.pipeline.prompts.fact_extract import build_fact_extract_messages
from agentmem.pipeline.short_id import (
    build_carry_over_id_mapper,
    build_entity_id_mapper,
    build_fact_carry_over_id_mapper,
)

_PREV = CarryOverEntity(
    uuid="538d26e7-0000-4000-8000-000000000001",
    name="Neoncorte Bio",
    qualifier="Biotech company.",
    summary="",
    entity_type="Company",
)
_GRAPH = CarryOverEntity(
    uuid="482bf711-0000-4000-8000-000000000002",
    name="Nebius for Startups",
    qualifier="Compute program.",
    summary="",
    entity_type="Grant Program",
)
_THIS_CHUNK = CarryOverEntity(
    uuid="772c4082-0000-4000-8000-000000000003",
    name="Nikolay Russkikh",
    qualifier="CEO of Neoncorte Bio.",
    summary="",
    entity_type="Person",
)

_CHUNK_TEXT = "Neoncorte Bio partners with Nebius for Startups."


def test_format_current_chunk_text_block_uses_xml_tags():
    block = format_current_chunk_text_block("Line one.\nLine two.")
    assert block == (
        "Current chunk text:\n"
        "<current_chunk_text>\n"
        "Line one.\n"
        "Line two.\n"
        "</current_chunk_text>"
    )


def _entity_messages(
        *,
        prev_chunk_entities: list[CarryOverEntity],
        graph_similar_entities: list[CarryOverEntity],
) -> tuple[str, str]:
    carry_over = prev_chunk_entities + graph_similar_entities
    id_mapper = build_carry_over_id_mapper(carry_over)
    messages = build_entity_extract_messages(
        _CHUNK_TEXT,
        prev_chunk_entities=prev_chunk_entities,
        graph_similar_entities=graph_similar_entities,
        id_mapper=id_mapper,
    )
    return messages[0].content, messages[1].content


def test_entity_extract_user_omits_both_reference_sections_when_empty():
    _, user = _entity_messages(prev_chunk_entities=[], graph_similar_entities=[])
    intro, rest = user.split("\n\n", maxsplit=1)
    assert intro.startswith("Your entity list is the endpoint set")
    assert rest.startswith("Current chunk text:\n<current_chunk_text>")
    assert "Entities extracted from the previous chunk:" not in user
    assert "Similar entities found in the graph:" not in user


def test_entity_extract_user_includes_both_reference_sections():
    _, user = _entity_messages(prev_chunk_entities=[_PREV], graph_similar_entities=[_GRAPH])
    assert "Entities extracted from the previous chunk:" in user
    assert "Similar entities found in the graph:" in user
    prev_block = user.split("Entities extracted from the previous chunk:\n", maxsplit=1)[1]
    prev_block = prev_block.split("\n\nSimilar entities found in the graph:\n", maxsplit=1)[0]
    graph_block = user.split("Similar entities found in the graph:\n", maxsplit=1)[1]
    graph_block = graph_block.split("\n\nCurrent chunk text:\n", maxsplit=1)[0]
    assert json.loads(prev_block.strip()) == [
        {"id": "538d26e7", "name": "Neoncorte Bio", "qualifier": "Biotech company."},
    ]
    assert json.loads(graph_block.strip()) == [
        {"id": "482bf711", "name": "Nebius for Startups", "qualifier": "Compute program."},
    ]


def test_entity_extract_user_wraps_chunk_in_current_chunk_text_tags():
    _, user = _entity_messages(prev_chunk_entities=[], graph_similar_entities=[_GRAPH])
    assert f"<current_chunk_text>\n{_CHUNK_TEXT}\n</current_chunk_text>" in user
    assert "\n---\n" not in user


def test_entity_extract_user_does_not_use_legacy_carry_over_wording():
    _, user = _entity_messages(prev_chunk_entities=[_PREV], graph_similar_entities=[_GRAPH])
    assert "Carry-over entities" not in user
    assert "tenant search hints" not in user
    assert "\nChunk text:\n" not in user


def test_entity_extract_system_has_blank_lines_between_sections():
    system, _ = _entity_messages(prev_chunk_entities=[], graph_similar_entities=[])
    assert "knowledge graph. Entities you return are endpoints" in system
    assert "such a relationship.\n\nENTITY RULES:" in system
    assert "extract the entity.\n\nNEGATIVE EXAMPLES" in system
    assert "use unchanged e1 instead.\n</EXAMPLE>\n\n<EXAMPLE>" in system
    assert "unchanged e1 instead.\n</EXAMPLE>\n\nOUTPUT DISCIPLINE:" in system
    assert "ENTITY RULES:\n\nScope and grounding" in system
    assert "Reference lists and deictic carry-over" in system
    assert "Return ONLY the JSON matching the response schema" in system
    assert "Entity name: a literal mention" not in system


def _fact_messages(
        *,
        target_entities: list[CarryOverEntity],
        prev_chunk_entities: list[CarryOverEntity],
        graph_similar_entities: list[CarryOverEntity],
        extract_unchanged_uuids: frozenset[str],
        prev_chunk_facts: list[CarryOverFact] | None = None,
) -> tuple[str, str]:
    prev_chunk_facts = prev_chunk_facts or []
    entity_id_mapper = build_entity_id_mapper(target_entities)
    fact_id_mapper = build_fact_carry_over_id_mapper(prev_chunk_facts)
    messages, _ = build_fact_extract_messages(
        _CHUNK_TEXT,
        target_entities,
        prev_chunk_facts,
        entity_id_mapper,
        fact_id_mapper,
        prev_chunk_entities=prev_chunk_entities,
        graph_similar_entities=graph_similar_entities,
        extract_unchanged_uuids=extract_unchanged_uuids,
    )
    return messages[0].content, messages[1].content


def test_fact_extract_user_omits_empty_entity_and_fact_sections():
    _, user = _fact_messages(
        target_entities=[_THIS_CHUNK],
        prev_chunk_entities=[],
        graph_similar_entities=[],
        extract_unchanged_uuids=frozenset(),
        prev_chunk_facts=[],
    )
    assert "Entities extracted or updated in this chunk:" in user
    assert "Entities from the previous chunk:" not in user
    assert "Similar entities found in the graph:" not in user
    assert "Facts from the previous chunk" not in user
    assert f"<current_chunk_text>\n{_CHUNK_TEXT}\n</current_chunk_text>" in user


def test_fact_extract_user_splits_this_chunk_prev_and_graph_entities():
    _, user = _fact_messages(
        target_entities=[_THIS_CHUNK, _PREV, _GRAPH],
        prev_chunk_entities=[_PREV],
        graph_similar_entities=[_GRAPH],
        extract_unchanged_uuids=frozenset({_PREV.uuid, _GRAPH.uuid}),
    )
    this_block = user.split("Entities extracted or updated in this chunk:\n", maxsplit=1)[1]
    this_block = this_block.split("\n\nEntities from the previous chunk:\n", maxsplit=1)[0]
    prev_block = user.split("Entities from the previous chunk:\n", maxsplit=1)[1]
    prev_block = prev_block.split("\n\nSimilar entities found in the graph:\n", maxsplit=1)[0]
    graph_block = user.split("Similar entities found in the graph:\n", maxsplit=1)[1]
    graph_block = graph_block.split("\n\nCurrent chunk text:\n", maxsplit=1)[0]
    assert json.loads(this_block.strip()) == [
        {
            "id": "772c4082",
            "name": "Nikolay Russkikh",
            "qualifier": "CEO of Neoncorte Bio.",
            "entity_type": "Person",
        },
    ]
    assert json.loads(prev_block.strip()) == [
        {
            "id": "538d26e7",
            "name": "Neoncorte Bio",
            "qualifier": "Biotech company.",
            "entity_type": "Company",
        },
    ]
    assert json.loads(graph_block.strip()) == [
        {
            "id": "482bf711",
            "name": "Nebius for Startups",
            "qualifier": "Compute program.",
            "entity_type": "Grant Program",
        },
    ]


def test_fact_extract_user_includes_prev_facts_section_only_when_non_empty():
    prev_fact = CarryOverFact(
        uuid="3838ff06-0000-4000-8000-000000000010",
        fact="Neoncorte Bio is a member of Nebius for Startups.",
        predicate="MEMBER_OF",
        source_uuid=_PREV.uuid,
        target_uuid=_GRAPH.uuid,
    )
    _, user = _fact_messages(
        target_entities=[_PREV, _GRAPH],
        prev_chunk_entities=[_PREV],
        graph_similar_entities=[_GRAPH],
        extract_unchanged_uuids=frozenset({_PREV.uuid, _GRAPH.uuid}),
        prev_chunk_facts=[prev_fact],
    )
    assert "Facts from the previous chunk (use id only for updates):" in user
    facts_block = user.split("Facts from the previous chunk (use id only for updates):\n", maxsplit=1)[1]
    facts_block = facts_block.split("\n\nCurrent chunk text:\n", maxsplit=1)[0]
    assert json.loads(facts_block.strip()) == [
        {
            "id": "3838ff06",
            "fact": "Neoncorte Bio is a member of Nebius for Startups.",
            "source": "538d26e7",
            "target": "482bf711",
        },
    ]


def test_fact_extract_user_does_not_use_legacy_section_wording():
    _, user = _fact_messages(
        target_entities=[_THIS_CHUNK, _PREV],
        prev_chunk_entities=[_PREV],
        graph_similar_entities=[],
        extract_unchanged_uuids=frozenset({_PREV.uuid}),
    )
    assert "Existing entities (from prior chunks / carry-over):" not in user
    assert "Carry-over facts from the previous chunk" not in user
    assert "endpoints must come from either list" not in user
    assert "endpoints must come from any list below" in user


def test_fact_extract_system_has_blank_lines_between_sections():
    system, _ = _fact_messages(
        target_entities=[_THIS_CHUNK],
        prev_chunk_entities=[],
        graph_similar_entities=[],
        extract_unchanged_uuids=frozenset(),
    )
    assert "knowledge graph. Return only fact changes" in system
    assert "previous chunk.\n\nFACT RULES:" in system
    assert "OUTPUT DISCIPLINE:" in system
