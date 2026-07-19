import json

from agentmem.config import MIN_FACT_LENGTH
from agentmem.models.extraction import (
    CarryOverEntity,
    CarryOverFact,
    FactExtractLLMItem,
)
from agentmem.pipeline.prompts.fact_extract import build_fact_extract_messages
from agentmem.pipeline.short_id import (
    build_entity_id_mapper,
    build_fact_carry_over_id_mapper,
)
from agentmem.pipeline.validate_fact_extract import (
    remap_fact_llm_ids,
    resolve_entity_endpoint,
    validate_fact_extract_batch,
)

_ALICE = CarryOverEntity(
    uuid="a1b2c3d4-e5f6-7890-abcd-ef1234567890",
    name="Alice",
    qualifier="Employee at Acme Corp.",
    summary="Employee at Acme Corp.",
)
_ACME = CarryOverEntity(
    uuid="e5f6g7h8-e5f6-7890-abcd-ef1234567890",
    name="Acme Corp",
    qualifier="Technology company.",
    summary="Technology company.",
)
_COMPANY_X = CarryOverEntity(
    uuid="c0ffee00-0000-4000-8000-000000000001",
    name="CompanyX",
    qualifier="A company mentioned in the chunk.",
    summary="A company mentioned in the chunk.",
)


def _validate(
        items: list[FactExtractLLMItem],
        target_entities: list[CarryOverEntity],
        prev_chunk_facts: list[CarryOverFact] | None = None,
):
    prev_chunk_facts = prev_chunk_facts or []
    entity_id_mapper = build_entity_id_mapper(target_entities)
    fact_id_mapper = build_fact_carry_over_id_mapper(prev_chunk_facts)
    remapped = remap_fact_llm_ids(
        items,
        fact_id_mapper=fact_id_mapper,
        entity_id_mapper=entity_id_mapper,
        target_entities=target_entities,
    )
    return validate_fact_extract_batch(remapped)


def test_accepts_binary_fact_by_entity_name():
    changes, warnings = _validate(
        [
            FactExtractLLMItem(
                fact="Alice works at Acme Corp.",
                source="Alice",
                target="Acme Corp",
            ),
        ],
        target_entities=[_ALICE, _ACME],
    )
    assert not warnings
    assert len(changes) == 1
    assert changes[0].source_uuid == _ALICE.uuid
    assert changes[0].target_uuid == _ACME.uuid
    assert changes[0].uuid is None


def test_accepts_endpoints_by_entity_id():
    changes, warnings = _validate(
        [
            FactExtractLLMItem(
                fact="Alice works at Acme Corp.",
                source="a1b2c3d4",
                target="e5f6g7h8",
            ),
        ],
        target_entities=[_ALICE, _ACME],
    )
    assert not warnings
    assert changes[0].source_uuid == _ALICE.uuid
    assert changes[0].target_uuid == _ACME.uuid


def test_accepts_unary_self_loop():
    changes, warnings = _validate(
        [
            FactExtractLLMItem(
                fact="CompanyX was founded in 2020.",
                source="CompanyX",
                target="CompanyX",
            ),
        ],
        target_entities=[_COMPANY_X],
    )
    assert not warnings
    assert len(changes) == 1
    assert changes[0].source_uuid == _COMPANY_X.uuid
    assert changes[0].target_uuid == _COMPANY_X.uuid


def test_accepts_empty_batch_without_warnings():
    changes, warnings = _validate([], target_entities=[_ALICE, _ACME])
    assert changes == []
    assert warnings == []


def test_null_string_id_treated_as_new_fact_insert():
    changes, warnings = _validate(
        [
            FactExtractLLMItem(
                fact="Alice works at Acme Corp.",
                source="Alice",
                target="Acme Corp",
                id="null",
            ),
        ],
        target_entities=[_ALICE, _ACME],
    )
    assert not warnings
    assert len(changes) == 1
    assert changes[0].uuid is None


def test_binds_carry_over_update_by_id():
    carry_over = [
        CarryOverFact(
            uuid="f1a2b3c4-e5f6-7890-abcd-ef1234567890",
            fact="Old fact text here.",
            predicate="WORKS_AT",
            source_uuid=_ALICE.uuid,
            target_uuid=_ACME.uuid,
        ),
    ]
    changes, warnings = _validate(
        [
            FactExtractLLMItem(
                id="f1a2b3c4",
                fact="Updated fact from chunk 2.",
                source="a1b2c3d4",
                target="e5f6g7h8",
            ),
        ],
        target_entities=[_ALICE, _ACME],
        prev_chunk_facts=carry_over,
    )
    assert not warnings
    assert len(changes) == 1
    assert changes[0].uuid == carry_over[0].uuid
    assert changes[0].fact == "Updated fact from chunk 2."


def test_rejects_empty_fact_text():
    changes, warnings = _validate(
        [FactExtractLLMItem(fact="   ", source="Alice", target="Acme Corp")],
        target_entities=[_ALICE, _ACME],
    )
    assert not changes
    assert any("empty fact text" in warning for warning in warnings)


def test_rejects_short_fact_text():
    changes, warnings = _validate(
        [FactExtractLLMItem(fact="short", source="Alice", target="Acme Corp")],
        target_entities=[_ALICE, _ACME],
    )
    assert not changes
    assert any("too short" in warning for warning in warnings)
    assert any(str(MIN_FACT_LENGTH) in warning for warning in warnings)


def test_rejects_unresolved_endpoint():
    changes, warnings = _validate(
        [
            FactExtractLLMItem(
                fact="Someone works at Unknown Corp.",
                source="Alice",
                target="Unknown Corp",
            ),
        ],
        target_entities=[_ALICE, _ACME],
    )
    assert not changes
    assert any("unresolved target" in warning for warning in warnings)


def test_rejects_unresolved_source():
    changes, warnings = _validate(
        [
            FactExtractLLMItem(
                fact="Unknown person works at Acme Corp.",
                source="Unknown Person",
                target="Acme Corp",
            ),
        ],
        target_entities=[_ALICE, _ACME],
    )
    assert not changes
    assert any("unresolved source" in warning for warning in warnings)


def test_rejects_orphan_carry_over_fact_id():
    changes, warnings = _validate(
        [
            FactExtractLLMItem(
                id="deadbeef",
                fact="Updated fact from chunk 2.",
                source="Alice",
                target="Acme Corp",
            ),
        ],
        target_entities=[_ALICE, _ACME],
    )
    assert not changes
    assert any("unresolved carry-over fact id" in warning for warning in warnings)


def test_rejects_duplicate_in_batch():
    changes, warnings = _validate(
        [
            FactExtractLLMItem(
                fact="Alice works at Acme Corp.",
                source="Alice",
                target="Acme Corp",
            ),
            FactExtractLLMItem(
                fact="alice works at acme corp.",
                source="a1b2c3d4",
                target="e5f6g7h8",
            ),
        ],
        target_entities=[_ALICE, _ACME],
    )
    assert len(changes) == 1
    assert any("duplicate fact in batch" in warning for warning in warnings)


def test_rejects_ambiguous_entity_name():
    ambiguous = [
        CarryOverEntity(
            uuid="aaaa1111-0000-4000-8000-000000000001",
            name="Acme Corp",
            qualifier="First.",
            summary="First.",
        ),
        CarryOverEntity(
            uuid="bbbb2222-0000-4000-8000-000000000002",
            name="acme corp",
            qualifier="Second.",
            summary="Second.",
        ),
    ]
    changes, warnings = _validate(
        [
            FactExtractLLMItem(
                fact="Alice works at Acme Corp.",
                source="Alice",
                target="Acme Corp",
            ),
        ],
        target_entities=[_ALICE, *ambiguous],
    )
    assert not changes
    assert any("unresolved target" in warning for warning in warnings)


def test_resolve_entity_endpoint_by_id_and_name():
    entity_id_mapper = build_entity_id_mapper([_ALICE, _ACME])
    target_entities = [_ALICE, _ACME]
    assert resolve_entity_endpoint(
        "a1b2c3d4",
        entity_id_mapper=entity_id_mapper,
        target_entities=target_entities,
    ) == _ALICE.uuid
    assert resolve_entity_endpoint(
        "Acme Corp",
        entity_id_mapper=entity_id_mapper,
        target_entities=target_entities,
    ) == _ACME.uuid


def test_resolve_entity_endpoint_ambiguous_name_returns_none():
    ambiguous = [
        CarryOverEntity(
            uuid="aaaa1111-0000-4000-8000-000000000001",
            name="Acme Corp",
            qualifier="First.",
            summary="First.",
        ),
        CarryOverEntity(
            uuid="bbbb2222-0000-4000-8000-000000000002",
            name="acme corp",
            qualifier="Second.",
            summary="Second.",
        ),
    ]
    entity_id_mapper = build_entity_id_mapper([_ALICE, *ambiguous])
    assert resolve_entity_endpoint(
        "Acme Corp",
        entity_id_mapper=entity_id_mapper,
        target_entities=[_ALICE, *ambiguous],
    ) is None


def _parse_fact_extract_entity_block(block: str) -> list[dict]:
    block = block.strip()
    if block.startswith("("):
        return []
    return json.loads(block)


def _parse_fact_extract_user_payload(
        user_content: str,
) -> tuple[list[dict], list[dict], list[dict], list[dict]]:
    _, rest = user_content.split(
        "Target entities for this chunk (endpoints must come from any list below):\n\n",
        maxsplit=1,
    )
    rest, _ = rest.split("\n\nCurrent chunk text:\n", maxsplit=1)

    section_titles = {
        "this_chunk": "Entities extracted or updated in this chunk:\n",
        "from_prev": "Entities from the previous chunk:\n",
        "from_graph": "Similar entities found in the graph:\n",
        "prev_facts": "Facts from the previous chunk (use id only for updates):\n",
    }
    positions: list[tuple[int, str]] = []
    for key, title in section_titles.items():
        index = rest.find(title)
        if index != -1:
            positions.append((index, key))
    positions.sort()

    sections = {
        "this_chunk": [],
        "from_prev": [],
        "from_graph": [],
        "prev_facts": [],
    }
    for index, (start, key) in enumerate(positions):
        title = section_titles[key]
        content_start = start + len(title)
        content_end = positions[index + 1][0] if index + 1 < len(positions) else len(rest)
        sections[key] = _parse_fact_extract_entity_block(rest[content_start:content_end])

    return (
        sections["this_chunk"],
        sections["from_prev"],
        sections["from_graph"],
        sections["prev_facts"],
    )


def test_build_fact_extract_messages_payload():
    carry_over = [
        CarryOverFact(
            uuid="f1a2b3c4-e5f6-7890-abcd-ef1234567890",
            fact="Old fact text here.",
            predicate="WORKS_AT",
            source_uuid=_ALICE.uuid,
            target_uuid=_ACME.uuid,
        ),
    ]
    entity_id_mapper = build_entity_id_mapper([_ALICE, _ACME])
    fact_id_mapper = build_fact_carry_over_id_mapper(carry_over)
    messages, warnings = build_fact_extract_messages(
        "Alice joined Acme Corp this year.",
        [_ALICE, _ACME],
        carry_over,
        entity_id_mapper,
        fact_id_mapper,
        prev_chunk_entities=[_ACME],
        graph_similar_entities=[],
        extract_unchanged_uuids=frozenset({_ACME.uuid}),
    )
    assert not warnings
    system_content = messages[0].content
    assert "Self-loop (source = target) ONLY" in system_content
    assert "directed edge source → target" in system_content
    assert "fact, source, target" in system_content
    assert "entity's qualifier" in system_content

    chunk_payload, from_prev_payload, from_graph_payload, carry_over_payload = (
        _parse_fact_extract_user_payload(messages[1].content)
    )
    assert chunk_payload == [
        {"id": "a1b2c3d4", "name": "Alice", "qualifier": _ALICE.qualifier},
    ]
    assert from_prev_payload == [
        {"id": "e5f6g7h8", "name": "Acme Corp", "qualifier": _ACME.qualifier},
    ]
    assert from_graph_payload == []
    assert carry_over_payload == [
        {
            "id": "f1a2b3c4",
            "fact": "Old fact text here.",
            "source": "a1b2c3d4",
            "target": "e5f6g7h8",
        },
    ]
    assert "Alice joined Acme Corp this year." in messages[1].content


def test_build_fact_extract_messages_entity_payload_omits_summary():
    entity_id_mapper = build_entity_id_mapper([_ALICE])
    messages, warnings = build_fact_extract_messages(
        "Alice joined Acme Corp this year.",
        [_ALICE],
        [],
        entity_id_mapper,
        build_fact_carry_over_id_mapper([]),
        prev_chunk_entities=[],
        graph_similar_entities=[],
        extract_unchanged_uuids=frozenset(),
    )
    assert not warnings
    user_content = messages[1].content
    assert '"summary"' not in user_content.split("Current chunk text:")[0]
    assert f'"qualifier": "{_ALICE.qualifier}"' in user_content


def test_skips_carry_over_fact_with_missing_endpoint():
    entity_id_mapper = build_entity_id_mapper([_ALICE, _ACME])
    fact_id_mapper = build_fact_carry_over_id_mapper([
        CarryOverFact(
            uuid="f1a2b3c4-e5f6-7890-abcd-ef1234567890",
            fact="Stale fact with dropped endpoint.",
            predicate="WORKS_AT",
            source_uuid=_ALICE.uuid,
            target_uuid="00000000-0000-4000-8000-000000000099",
        ),
    ])
    messages, warnings = build_fact_extract_messages(
        "Chunk text.",
        [_ALICE, _ACME],
        [
            CarryOverFact(
                uuid="f1a2b3c4-e5f6-7890-abcd-ef1234567890",
                fact="Stale fact with dropped endpoint.",
                predicate="WORKS_AT",
                source_uuid=_ALICE.uuid,
                target_uuid="00000000-0000-4000-8000-000000000099",
            ),
        ],
        entity_id_mapper,
        fact_id_mapper,
        prev_chunk_entities=[],
        graph_similar_entities=[],
        extract_unchanged_uuids=frozenset(),
    )
    assert not warnings
    assert "Stale fact with dropped endpoint." not in messages[1].content


def test_build_fact_extract_messages_splits_chunk_and_existing_entities():
    entity_id_mapper = build_entity_id_mapper([_ALICE, _ACME, _COMPANY_X])
    messages, warnings = build_fact_extract_messages(
        "CompanyX expanded operations.",
        [_ALICE, _ACME, _COMPANY_X],
        [],
        entity_id_mapper,
        build_fact_carry_over_id_mapper([]),
        prev_chunk_entities=[_ALICE, _ACME],
        graph_similar_entities=[],
        extract_unchanged_uuids=frozenset({_ALICE.uuid, _ACME.uuid}),
    )
    assert not warnings
    chunk_payload, from_prev_payload, from_graph_payload, carry_over_payload = (
        _parse_fact_extract_user_payload(messages[1].content)
    )
    assert chunk_payload == [
        {
            "id": entity_id_mapper.to_prompt_id(_COMPANY_X.uuid),
            "name": _COMPANY_X.name,
            "qualifier": _COMPANY_X.qualifier,
        },
    ]
    assert from_prev_payload == [
        {"id": "a1b2c3d4", "name": "Alice", "qualifier": _ALICE.qualifier},
        {"id": "e5f6g7h8", "name": "Acme Corp", "qualifier": _ACME.qualifier},
    ]
    assert from_graph_payload == []
    assert carry_over_payload == []
