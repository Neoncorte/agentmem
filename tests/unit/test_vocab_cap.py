from agentmem.config import CLASSIFY_VOCAB_CAP
from agentmem.pipeline.prompts.entity_classify import build_entity_classify_messages
from agentmem.pipeline.prompts.fact_classify import build_fact_classify_messages
from agentmem.pipeline.short_id import CarryOverIdMapper
from agentmem.pipeline.vocab_cap import apply_vocab_cap


def test_returns_empty_for_empty_vocabulary():
    assert apply_vocab_cap([], cap=50) == []


def test_returns_all_sorted_when_at_cap():
    items = [
        ("WORKS_AT", 10),
        ("LOCATED_IN", 5),
        ("FOUNDED", 1),
    ]
    result = apply_vocab_cap(items, cap=3)
    assert result == ["FOUNDED", "LOCATED_IN", "WORKS_AT"]


def test_returns_all_sorted_when_below_cap():
    items = [
        ("RARE", 1),
        ("COMMON", 100),
        ("MEDIUM", 10),
    ]
    result = apply_vocab_cap(items, cap=CLASSIFY_VOCAB_CAP)
    assert result == ["COMMON", "MEDIUM", "RARE"]


def test_caps_to_top_by_frequency_when_above_cap():
    items = [
        ("ALPHA", 1),
        ("BETA", 5),
        ("GAMMA", 3),
        ("DELTA", 5),
        ("EPSILON", 10),
    ]
    result = apply_vocab_cap(items, cap=3)
    assert result == ["EPSILON", "BETA", "DELTA"]


def test_breaks_frequency_ties_alphabetically():
    items = [
        ("ZULU", 5),
        ("ALPHA", 5),
        ("MIKE", 5),
    ]
    result = apply_vocab_cap(items, cap=2)
    assert result == ["ALPHA", "MIKE"]


def test_build_fact_classify_messages_notes_capped_vocabulary():
    messages = build_fact_classify_messages(
        changes=[],
        candidates_by_change=[],
        id_mapper=CarryOverIdMapper(id_to_uuid={}, uuid_to_id={}),
        entity_id_mapper=CarryOverIdMapper(id_to_uuid={}, uuid_to_id={}),
        predicates=["WORKS_AT", "LOCATED_IN"],
        predicate_vocab_capped=True,
        predicate_vocab_total=120,
    )
    user = messages[1].content
    assert "top 2 by frequency of 120" in user
    assert "new predicates allowed when none match" in user


def test_build_fact_classify_messages_uncapped_unchanged():
    messages = build_fact_classify_messages(
        changes=[],
        candidates_by_change=[],
        id_mapper=CarryOverIdMapper(id_to_uuid={}, uuid_to_id={}),
        entity_id_mapper=CarryOverIdMapper(id_to_uuid={}, uuid_to_id={}),
        predicates=["WORKS_AT"],
        predicate_vocab_capped=False,
        predicate_vocab_total=1,
    )
    user = messages[1].content
    assert "top 2 by frequency" not in user
    assert "soft vocabulary, prefer reuse when equivalent" in user


def test_build_entity_classify_messages_notes_capped_vocabulary():
    messages = build_entity_classify_messages(
        changes=[],
        candidates_by_change=[],
        id_mapper=CarryOverIdMapper(id_to_uuid={}, uuid_to_id={}),
        entity_types=["Person", "Organization"],
        entity_type_vocab_capped=True,
        entity_type_vocab_total=80,
    )
    user = messages[1].content
    assert "top 2 by frequency of 80" in user
    assert "new types allowed when none match" in user


def test_build_entity_classify_messages_uncapped_unchanged():
    messages = build_entity_classify_messages(
        changes=[],
        candidates_by_change=[],
        id_mapper=CarryOverIdMapper(id_to_uuid={}, uuid_to_id={}),
        entity_types=["Person"],
        entity_type_vocab_capped=False,
        entity_type_vocab_total=1,
    )
    user = messages[1].content
    assert "top 2 by frequency" not in user
    assert "soft vocabulary, not exhaustive" in user
