from agentmem.config import MIN_FACT_LENGTH
from agentmem.models.extraction import (
    CarryOverEntity,
    CarryOverFact,
    FactClassifyCandidate,
    FactClassifyLLMItem,
    FactExtractChange,
)
from agentmem.pipeline.normalize import compute_fact_hash
from agentmem.pipeline.short_id import build_fact_classify_id_mapper
from agentmem.pipeline.validate_fact_classify import (
    remap_classify_llm_ids,
    validate_fact_classify_batch,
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
_BOB = CarryOverEntity(
    uuid="b0bb0000-0000-4000-8000-000000000001",
    name="Bob",
    qualifier="Another employee.",
    summary="Another employee.",
)


def _validate(
        items: list[FactClassifyLLMItem],
        *,
        changes: list[FactExtractChange],
        carry_over: list[CarryOverFact] | None = None,
        candidates: list[FactClassifyCandidate] | None = None,
        known_hashes: dict[tuple[str, str, str], str] | None = None,
        target_entities: list[CarryOverEntity] | None = None,
):
    carry_over = carry_over or []
    candidates = candidates or []
    known_hashes = known_hashes or {}
    target_entities = target_entities or [_ALICE, _ACME]
    id_mapper = build_fact_classify_id_mapper(candidates, carry_over, changes)
    matched: dict[str, CarryOverFact | FactClassifyCandidate] = {}
    for fact in carry_over:
        matched[fact.uuid] = fact
    for candidate in candidates:
        matched[candidate.uuid] = candidate
    remapped = remap_classify_llm_ids(items, id_mapper)
    return validate_fact_classify_batch(
        remapped,
        changes=changes,
        id_mapper=id_mapper,
        matched_facts=matched,
        known_hashes_in_group=known_hashes,
        target_entity_uuids={entity.uuid for entity in target_entities},
    )


def test_accepts_insert_without_id():
    change = FactExtractChange(
        fact="Alice works at Acme Corp.",
        source_uuid=_ALICE.uuid,
        target_uuid=_ACME.uuid,
    )
    classified, warnings = _validate(
        [
            FactClassifyLLMItem(
                action="insert",
                id=None,
                fact="Alice works at Acme Corp.",
                predicate="WORKS_AT",
            ),
        ],
        changes=[change],
    )
    assert not warnings
    assert len(classified) == 1
    assert classified[0].action == "insert"
    assert classified[0].predicate == "WORKS_AT"


def test_rejects_insert_with_id():
    change = FactExtractChange(
        fact="Alice works at Acme Corp.",
        source_uuid=_ALICE.uuid,
        target_uuid=_ACME.uuid,
    )
    classified, warnings = _validate(
        [
            FactClassifyLLMItem(
                action="insert",
                id="00000001",
                fact="Alice works at Acme Corp.",
                predicate="WORKS_AT",
            ),
        ],
        changes=[change],
    )
    assert not classified
    assert any("insert action must not include id" in warning for warning in warnings)


def test_null_string_id_treated_as_insert():
    change = FactExtractChange(
        fact="Alice works at Acme Corp.",
        source_uuid=_ALICE.uuid,
        target_uuid=_ACME.uuid,
    )
    classified, warnings = _validate(
        [
            FactClassifyLLMItem(
                action="insert",
                id="null",
                fact="Alice works at Acme Corp.",
                predicate="WORKS_AT",
            ),
        ],
        changes=[change],
    )
    assert not warnings
    assert len(classified) == 1
    assert classified[0].action == "insert"


def test_rejects_orphan_id():
    change = FactExtractChange(
        fact="Alice works at Acme Corp.",
        source_uuid=_ALICE.uuid,
        target_uuid=_ACME.uuid,
    )
    classified, warnings = _validate(
        [
            FactClassifyLLMItem(
                action="update",
                id="deadbeef",
                fact="Alice works at Acme Corp.",
                predicate="WORKS_AT",
            ),
        ],
        changes=[change],
    )
    assert not classified
    assert any("unresolved id" in warning for warning in warnings)


def test_accepts_update_with_resolved_id():
    fact_uuid = "00000001-0000-4000-8000-000000000001"
    candidate = FactClassifyCandidate(
        uuid=fact_uuid,
        fact="Alice works at Acme Corp.",
        predicate="WORKS_AT",
        source_uuid=_ALICE.uuid,
        target_uuid=_ACME.uuid,
    )
    change = FactExtractChange(
        fact="Alice is employed at Acme Corp.",
        source_uuid=_ALICE.uuid,
        target_uuid=_ACME.uuid,
    )
    classified, warnings = _validate(
        [
            FactClassifyLLMItem(
                action="update",
                id="00000001",
                fact="Alice is employed at Acme Corp.",
                predicate="WORKS_AT",
            ),
        ],
        changes=[change],
        candidates=[candidate],
    )
    assert not warnings
    assert len(classified) == 1
    assert classified[0].uuid == fact_uuid
    assert classified[0].action == "update"


def test_accepts_unchanged_with_resolved_id():
    fact_uuid = "00000001-0000-4000-8000-000000000001"
    carry_over = [
        CarryOverFact(
            uuid=fact_uuid,
            fact="Alice works at Acme Corp.",
            predicate="WORKS_AT",
            source_uuid=_ALICE.uuid,
            target_uuid=_ACME.uuid,
        ),
    ]
    change = FactExtractChange(
        fact="Alice works at Acme Corp.",
        source_uuid=_ALICE.uuid,
        target_uuid=_ACME.uuid,
    )
    classified, warnings = _validate(
        [
            FactClassifyLLMItem(
                action="unchanged",
                id="00000001",
                fact="Alice works at Acme Corp.",
                predicate="WORKS_AT",
            ),
        ],
        changes=[change],
        carry_over=carry_over,
    )
    assert not warnings
    assert len(classified) == 1
    assert classified[0].uuid == fact_uuid
    assert classified[0].action == "unchanged"


def test_accepts_predicate_reuse_from_vocabulary():
    change = FactExtractChange(
        fact="Alice is employed at Acme Corp.",
        source_uuid=_ALICE.uuid,
        target_uuid=_ACME.uuid,
    )
    classified, warnings = _validate(
        [
            FactClassifyLLMItem(
                action="insert",
                id=None,
                fact="Alice is employed at Acme Corp.",
                predicate="WORKS_AT",
            ),
        ],
        changes=[change],
    )
    assert not warnings
    assert classified[0].predicate == "WORKS_AT"


def test_rejects_invalid_predicate():
    change = FactExtractChange(
        fact="Alice works at Acme Corp.",
        source_uuid=_ALICE.uuid,
        target_uuid=_ACME.uuid,
    )
    classified, warnings = _validate(
        [
            FactClassifyLLMItem(
                action="insert",
                id=None,
                fact="Alice works at Acme Corp.",
                predicate="works-at",
            ),
        ],
        changes=[change],
    )
    assert not classified
    assert any("invalid predicate" in warning for warning in warnings)


def test_rejects_fact_text_too_short():
    change = FactExtractChange(
        fact="Short fact.",
        source_uuid=_ALICE.uuid,
        target_uuid=_ACME.uuid,
    )
    classified, warnings = _validate(
        [
            FactClassifyLLMItem(
                action="insert",
                id=None,
                fact="x" * (MIN_FACT_LENGTH - 1),
                predicate="WORKS_AT",
            ),
        ],
        changes=[change],
    )
    assert not classified
    assert any("fact text too short" in warning for warning in warnings)


def test_rejects_invalid_action():
    change = FactExtractChange(
        fact="Alice works at Acme Corp.",
        source_uuid=_ALICE.uuid,
        target_uuid=_ACME.uuid,
    )
    classified, warnings = _validate(
        [
            FactClassifyLLMItem.model_construct(
                action="merge",
                id=None,
                fact="Alice works at Acme Corp.",
                predicate="WORKS_AT",
            ),
        ],
        changes=[change],
    )
    assert not classified
    assert any("invalid action" in warning for warning in warnings)


def test_rejects_duplicate_insert_in_group():
    change = FactExtractChange(
        fact="Alice works at Acme Corp.",
        source_uuid=_ALICE.uuid,
        target_uuid=_ACME.uuid,
    )
    fact_hash = compute_fact_hash("Alice works at Acme Corp.")
    known_hashes = {
        (change.source_uuid, change.target_uuid, fact_hash): (
            "00000001-0000-4000-8000-000000000001"
        ),
    }
    classified, warnings = _validate(
        [
            FactClassifyLLMItem(
                action="insert",
                id=None,
                fact="Alice works at Acme Corp.",
                predicate="WORKS_AT",
            ),
        ],
        changes=[change],
        known_hashes=known_hashes,
    )
    assert not classified
    assert any("duplicate fact hash" in warning for warning in warnings)


def test_accepts_update_with_inverted_endpoints():
    fact_uuid = "00000001-0000-4000-8000-000000000001"
    candidate = FactClassifyCandidate(
        uuid=fact_uuid,
        fact="NVIDIA Inception provides GPU ecosystem support to Neoncorte Bio.",
        predicate="PROVIDES",
        source_uuid=_ACME.uuid,
        target_uuid=_ALICE.uuid,
    )
    change = FactExtractChange(
        fact="NVIDIA Inception provides GPU ecosystem support to Neoncorte Bio.",
        source_uuid=_ALICE.uuid,
        target_uuid=_ACME.uuid,
    )
    classified, warnings = _validate(
        [
            FactClassifyLLMItem(
                action="update",
                id="00000001",
                fact="NVIDIA Inception provides GPU ecosystem support to Neoncorte Bio.",
                predicate="PROVIDES",
            ),
        ],
        changes=[change],
        candidates=[candidate],
    )
    assert not warnings
    assert len(classified) == 1
    assert classified[0].uuid == fact_uuid
    assert classified[0].source_uuid == _ALICE.uuid
    assert classified[0].target_uuid == _ACME.uuid


def test_accepts_unchanged_with_inverted_endpoints():
    fact_uuid = "00000001-0000-4000-8000-000000000001"
    candidate = FactClassifyCandidate(
        uuid=fact_uuid,
        fact="Vasya and Petya are friends.",
        predicate="FRIENDS_WITH",
        source_uuid=_BOB.uuid,
        target_uuid=_ALICE.uuid,
    )
    change = FactExtractChange(
        fact="Vasya and Petya are friends.",
        source_uuid=_ALICE.uuid,
        target_uuid=_BOB.uuid,
    )
    classified, warnings = _validate(
        [
            FactClassifyLLMItem(
                action="unchanged",
                id="00000001",
                fact="Vasya and Petya are friends.",
                predicate="FRIENDS_WITH",
            ),
        ],
        changes=[change],
        candidates=[candidate],
        target_entities=[_ALICE, _ACME, _BOB],
    )
    assert not warnings
    assert len(classified) == 1
    assert classified[0].action == "unchanged"


def test_rejects_duplicate_insert_in_inverted_group():
    change = FactExtractChange(
        fact="Vasya and Petya are friends.",
        source_uuid=_ALICE.uuid,
        target_uuid=_BOB.uuid,
    )
    fact_hash = compute_fact_hash("Vasya and Petya are friends.")
    known_hashes = {
        (_BOB.uuid, _ALICE.uuid, fact_hash): (
            "00000001-0000-4000-8000-000000000001"
        ),
    }
    classified, warnings = _validate(
        [
            FactClassifyLLMItem(
                action="insert",
                id=None,
                fact="Vasya and Petya are friends.",
                predicate="FRIENDS_WITH",
            ),
        ],
        changes=[change],
        known_hashes=known_hashes,
        target_entities=[_ALICE, _BOB],
    )
    assert not classified
    assert any("duplicate fact hash" in warning for warning in warnings)


def test_rejects_cross_group_id_for_update():
    other_group_fact = FactClassifyCandidate(
        uuid="00000002-0000-4000-8000-000000000002",
        fact="Bob works at Acme Corp.",
        predicate="WORKS_AT",
        source_uuid=_BOB.uuid,
        target_uuid=_ACME.uuid,
    )
    change = FactExtractChange(
        fact="Alice works at Acme Corp.",
        source_uuid=_ALICE.uuid,
        target_uuid=_ACME.uuid,
    )
    classified, warnings = _validate(
        [
            FactClassifyLLMItem(
                action="update",
                id="00000002",
                fact="Alice works at Acme Corp.",
                predicate="WORKS_AT",
            ),
        ],
        changes=[change],
        candidates=[other_group_fact],
        target_entities=[_ALICE, _ACME, _BOB],
    )
    assert not classified
    assert any("does not match change endpoints" in warning for warning in warnings)


def test_rejects_duplicate_insert_in_batch():
    change = FactExtractChange(
        fact="Alice works at Acme Corp.",
        source_uuid=_ALICE.uuid,
        target_uuid=_ACME.uuid,
    )
    classified, warnings = _validate(
        [
            FactClassifyLLMItem(
                action="insert",
                id=None,
                fact="Alice works at Acme Corp.",
                predicate="WORKS_AT",
            ),
            FactClassifyLLMItem(
                action="insert",
                id=None,
                fact="alice works at acme corp.",
                predicate="WORKS_AT",
            ),
        ],
        changes=[change, change],
    )
    assert len(classified) == 1
    assert any("duplicate insert in batch" in warning for warning in warnings)
