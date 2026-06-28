from agentmem.models.extraction import (
    CarryOverFact,
    ClassifiedFactChange,
    FactClassifyCandidate,
    FactExtractChange,
)
from agentmem.pipeline.target_fact_set import build_chunk_target_fact_set

_ALICE = "a1b2c3d4-e5f6-7890-abcd-ef1234567890"
_ACME = "e5f6g7h8-e5f6-7890-abcd-ef1234567890"

_CARRY_OVER_F = CarryOverFact(
    uuid="00000001-0000-4000-8000-000000000001",
    fact="Acme Corp operates in North America.",
    predicate="OPERATES_IN",
    source_uuid=_ACME,
    target_uuid="00000005-0000-4000-8000-000000000005",
)
_CARRY_OVER_G = CarryOverFact(
    uuid="00000002-0000-4000-8000-000000000002",
    fact="Alice works at Acme Corp.",
    predicate="WORKS_AT",
    source_uuid=_ALICE,
    target_uuid=_ACME,
)


def test_empty_changes_returns_prev_chunk_facts():
    prev = [_CARRY_OVER_F, _CARRY_OVER_G]
    result = build_chunk_target_fact_set(prev, [], [], matched_facts={})
    assert result == prev


def test_carry_through_excludes_changed_uuids():
    prev = [_CARRY_OVER_F, _CARRY_OVER_G]
    change = FactExtractChange(
        fact="Alice is employed at Acme Corp.",
        source_uuid=_ALICE,
        target_uuid=_ACME,
        uuid=_CARRY_OVER_G.uuid,
    )
    classified = [
        ClassifiedFactChange(
            action="update",
            uuid=_CARRY_OVER_G.uuid,
            fact="Alice is employed at Acme Corp.",
            predicate="WORKS_AT",
            source_uuid=_ALICE,
            target_uuid=_ACME,
        ),
    ]
    result = build_chunk_target_fact_set(prev, [change], classified, matched_facts={})
    assert len(result) == 2
    assert result[0] == _CARRY_OVER_F
    assert result[1].uuid == _CARRY_OVER_G.uuid
    assert result[1].fact == classified[0].fact


def test_insert_adds_new_record():
    change = FactExtractChange(
        fact="Bob works at Acme Corp.",
        source_uuid="b0bb0000-0000-4000-8000-000000000001",
        target_uuid=_ACME,
    )
    classified = [
        ClassifiedFactChange(
            action="insert",
            uuid="00000003-0000-4000-8000-000000000003",
            fact="Bob works at Acme Corp.",
            predicate="WORKS_AT",
            source_uuid=change.source_uuid,
            target_uuid=change.target_uuid,
        ),
    ]
    result = build_chunk_target_fact_set([], [change], classified, matched_facts={})
    assert len(result) == 1
    assert result[0].uuid == classified[0].uuid
    assert result[0].predicate == "WORKS_AT"


def test_unchanged_keeps_matched_fact_fields():
    matched = FactClassifyCandidate(
        uuid="00000004-0000-4000-8000-000000000004",
        fact="Canonical graph fact text.",
        predicate="WORKS_AT",
        source_uuid=_ALICE,
        target_uuid=_ACME,
    )
    change = FactExtractChange(
        fact="Alice works at Acme Corp.",
        source_uuid=_ALICE,
        target_uuid=_ACME,
    )
    classified = [
        ClassifiedFactChange(
            action="unchanged",
            uuid=matched.uuid,
            fact="Extract wording differs.",
            predicate="EMPLOYED_BY",
            source_uuid=_ALICE,
            target_uuid=_ACME,
        ),
    ]
    result = build_chunk_target_fact_set(
        [],
        [change],
        classified,
        matched_facts={matched.uuid: matched},
    )
    assert len(result) == 1
    assert result[0].fact == matched.fact
    assert result[0].predicate == matched.predicate


def test_carry_through_plus_classified_insert():
    prev = [_CARRY_OVER_F, _CARRY_OVER_G]
    change = FactExtractChange(
        fact="Bob works at Acme Corp.",
        source_uuid="b0bb0000-0000-4000-8000-000000000001",
        target_uuid=_ACME,
    )
    classified = [
        ClassifiedFactChange(
            action="insert",
            uuid="00000005-0000-4000-8000-000000000005",
            fact="Bob works at Acme Corp.",
            predicate="WORKS_AT",
            source_uuid=change.source_uuid,
            target_uuid=change.target_uuid,
        ),
    ]
    result = build_chunk_target_fact_set(prev, [change], classified, matched_facts={})
    assert len(result) == 3
    assert {fact.uuid for fact in result} == {
        _CARRY_OVER_F.uuid,
        _CARRY_OVER_G.uuid,
        classified[0].uuid,
    }
