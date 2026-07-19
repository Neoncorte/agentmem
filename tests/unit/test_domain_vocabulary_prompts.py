import json

from agentmem.models.domain_vocabulary import DomainVocabulary
from agentmem.pipeline.domain_vocabulary import (
    format_predicates_for_extract_hint,
    merge_recommended_vocab,
    predicate_to_extract_hint_label,
)
from agentmem.pipeline.prompts.entity_classify import build_entity_classify_messages
from agentmem.pipeline.prompts.entity_extract import build_entity_extract_messages
from agentmem.pipeline.prompts.fact_classify import build_fact_classify_messages
from agentmem.pipeline.prompts.fact_extract import build_fact_extract_messages
from agentmem.pipeline.short_id import (
    CarryOverIdMapper,
    build_entity_id_mapper,
    build_fact_carry_over_id_mapper,
)


def _empty_id_mapper() -> CarryOverIdMapper:
    return CarryOverIdMapper(id_to_uuid={}, uuid_to_id={})


def test_merge_recommended_vocab_preserves_recommended_order_and_dedupes_graph():
    recommended = ["Company", "Service", "Person"]
    graph_vocab = ["Solution Area", "Program", "Company"]
    assert merge_recommended_vocab(recommended, graph_vocab) == [
        "Company",
        "Service",
        "Person",
        "Solution Area",
        "Program",
    ]


def test_merge_recommended_vocab_returns_graph_when_recommended_empty():
    graph_vocab = ["Program", "Company"]
    assert merge_recommended_vocab([], graph_vocab) == ["Program", "Company"]


def test_domain_vocabulary_empty_lists_are_inactive():
    vocab = DomainVocabulary(
        recommended_entity_types=[],
        recommended_predicates=[],
    )
    assert vocab.is_empty()
    assert not vocab.has_entity_types()
    assert not vocab.has_predicates()


def test_entity_extract_includes_comma_separated_domain_hint():
    messages = build_entity_extract_messages(
        chunk_text="Industries We Serve: biotech.",
        prev_chunk_entities=[],
        graph_similar_entities=[],
        id_mapper=_empty_id_mapper(),
        recommended_entity_types=[
            "Company",
            "Person",
            "Industry",
            "Technology",
        ],
    )
    system = messages[0].content
    assert "DOMAIN ENTITY TYPE HINT (soft recommendation, not a whitelist):" in system
    assert "Company, Person, Industry, Technology" in system
    assert "Also extract any other discrete entities" in system
    assert '["Company"' not in system


def test_entity_extract_omits_domain_hint_without_recommended_types():
    baseline = build_entity_extract_messages(
        chunk_text="Chunk text.",
        prev_chunk_entities=[],
        graph_similar_entities=[],
        id_mapper=_empty_id_mapper(),
    )
    without_vocab = build_entity_extract_messages(
        chunk_text="Chunk text.",
        prev_chunk_entities=[],
        graph_similar_entities=[],
        id_mapper=_empty_id_mapper(),
        recommended_entity_types=None,
    )
    assert baseline[0].content == without_vocab[0].content
    assert "DOMAIN ENTITY TYPE HINT" not in baseline[0].content


def test_predicate_to_extract_hint_label_renders_human_readable_text():
    assert predicate_to_extract_hint_label("PROVIDES_SERVICE") == "Provides service"
    assert predicate_to_extract_hint_label("WORKS_AT") == "Works at"
    assert predicate_to_extract_hint_label("MEMBER_OF") == "Member of"
    assert (
            format_predicates_for_extract_hint(["PROVIDES_SERVICE", "WORKS_AT"])
            == "Provides service, Works at"
    )


def test_fact_extract_includes_comma_separated_predicate_hint():
    entity_id_mapper = build_entity_id_mapper([])
    messages, warnings = build_fact_extract_messages(
        chunk_text="Alice works at Acme.",
        target_entities=[],
        prev_chunk_facts=[],
        entity_id_mapper=entity_id_mapper,
        fact_id_mapper=build_fact_carry_over_id_mapper([]),
        prev_chunk_entities=[],
        graph_similar_entities=[],
        extract_unchanged_uuids=frozenset(),
        recommended_predicates=["PROVIDES_SERVICE", "MEMBER_OF", "WORKS_AT"],
    )
    assert not warnings
    system = messages[0].content
    assert "DOMAIN RELATIONSHIP HINT (soft recommendation, not a whitelist):" in system
    assert "Provides service, Member of, Works at" in system
    assert "PROVIDES_SERVICE" not in system
    assert "Also extract any other facts" in system
    assert '["PROVIDES_SERVICE"' not in system


def test_fact_extract_omits_domain_hint_without_recommended_predicates():
    entity_id_mapper = build_entity_id_mapper([])
    baseline, _ = build_fact_extract_messages(
        chunk_text="Chunk text.",
        target_entities=[],
        prev_chunk_facts=[],
        entity_id_mapper=entity_id_mapper,
        fact_id_mapper=build_fact_carry_over_id_mapper([]),
        prev_chunk_entities=[],
        graph_similar_entities=[],
        extract_unchanged_uuids=frozenset(),
    )
    without_vocab, _ = build_fact_extract_messages(
        chunk_text="Chunk text.",
        target_entities=[],
        prev_chunk_facts=[],
        entity_id_mapper=entity_id_mapper,
        fact_id_mapper=build_fact_carry_over_id_mapper([]),
        prev_chunk_entities=[],
        graph_similar_entities=[],
        extract_unchanged_uuids=frozenset(),
        recommended_predicates=None,
    )
    assert baseline[0].content == without_vocab[0].content
    assert "DOMAIN RELATIONSHIP HINT" not in baseline[0].content


def test_entity_classify_cold_start_uses_recommended_types_in_vocab_block():
    recommended = ["Company", "Person", "Publication", "Service"]
    messages = build_entity_classify_messages(
        changes=[],
        candidates_by_change=[],
        id_mapper=_empty_id_mapper(),
        entity_types=merge_recommended_vocab(recommended, []),
    )
    user = messages[1].content
    assert "Known entity types in this tenant (soft vocabulary, not exhaustive):" in user
    assert json.loads(user.split("\n\n", maxsplit=1)[0].split("\n", maxsplit=1)[1]) == recommended
    assert "(none yet for this tenant)" not in user


def test_entity_classify_warm_merge_lists_recommended_before_graph_types():
    recommended = ["Company", "Service", "Person"]
    graph_vocab = ["Solution Area", "Program", "Company"]
    merged = merge_recommended_vocab(recommended, graph_vocab)
    messages = build_entity_classify_messages(
        changes=[],
        candidates_by_change=[],
        id_mapper=_empty_id_mapper(),
        entity_types=merged,
    )
    user = messages[1].content
    vocab_json = user.split("\n\n", maxsplit=1)[0].split("\n", maxsplit=1)[1]
    assert json.loads(vocab_json) == [
        "Company",
        "Service",
        "Person",
        "Solution Area",
        "Program",
    ]


def test_entity_classify_without_recommended_unchanged_for_empty_graph():
    messages = build_entity_classify_messages(
        changes=[],
        candidates_by_change=[],
        id_mapper=_empty_id_mapper(),
        entity_types=merge_recommended_vocab([], []),
    )
    user = messages[1].content
    assert "(none yet for this tenant)" in user
    assert "DOMAIN ENTITY TYPE HINT" not in messages[0].content


def test_fact_classify_cold_start_uses_recommended_predicates_in_vocab_block():
    recommended = ["PROVIDES_SERVICE", "MEMBER_OF", "PUBLISHED"]
    messages = build_fact_classify_messages(
        changes=[],
        candidates_by_change=[],
        id_mapper=_empty_id_mapper(),
        entity_id_mapper=_empty_id_mapper(),
        predicates=merge_recommended_vocab(recommended, []),
    )
    user = messages[1].content
    assert "Known predicates in this tenant" in user
    vocab_json = user.split("\n\n", maxsplit=1)[0].split("\n", maxsplit=1)[1]
    assert json.loads(vocab_json) == recommended
    assert "(none yet for this tenant)" not in user


def test_fact_classify_warm_merge_lists_recommended_before_graph_predicates():
    recommended = ["PROVIDES_SERVICE", "MEMBER_OF", "PUBLISHED"]
    graph_vocab = ["PROVIDES_SOLUTION_AREA", "MEMBER_OF_PROGRAM"]
    merged = merge_recommended_vocab(recommended, graph_vocab)
    messages = build_fact_classify_messages(
        changes=[],
        candidates_by_change=[],
        id_mapper=_empty_id_mapper(),
        entity_id_mapper=_empty_id_mapper(),
        predicates=merged,
    )
    user = messages[1].content
    vocab_json = user.split("\n\n", maxsplit=1)[0].split("\n", maxsplit=1)[1]
    assert json.loads(vocab_json) == [
        "PROVIDES_SERVICE",
        "MEMBER_OF",
        "PUBLISHED",
        "PROVIDES_SOLUTION_AREA",
        "MEMBER_OF_PROGRAM",
    ]


def test_fact_classify_capped_intro_uses_graph_count_not_merged_length():
    recommended = ["PROVIDES_SERVICE", "MEMBER_OF"]
    graph_vocab = ["WORKS_AT", "LOCATED_IN", "PUBLISHED"]
    merged = merge_recommended_vocab(recommended, graph_vocab)
    messages = build_fact_classify_messages(
        changes=[],
        candidates_by_change=[],
        id_mapper=_empty_id_mapper(),
        entity_id_mapper=_empty_id_mapper(),
        predicates=merged,
        predicate_vocab_capped=True,
        predicate_vocab_total=120,
        graph_vocab_display_count=len(graph_vocab),
    )
    user = messages[1].content
    assert "top 3 by frequency of 120" in user
    assert "top 5 by frequency of 120" not in user
