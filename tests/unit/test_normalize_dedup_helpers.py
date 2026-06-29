from agentmem.pipeline.normalize import (
    compute_fact_hash,
    normalize_entity_name,
)


def test_normalize_entity_name_is_case_and_whitespace_insensitive():
    assert normalize_entity_name("  Neoncorte   Bio ") == normalize_entity_name("neoncorte bio")


def test_compute_fact_hash_is_stable_for_normalized_fact_text():
    first = compute_fact_hash("Neoncorte Bio   engineers enzymes.")
    second = compute_fact_hash("neoncorte bio engineers enzymes.")
    assert first == second


def test_different_fact_text_produces_different_hash():
    assert compute_fact_hash("Fact one about Acme.") != compute_fact_hash("Fact two about Acme.")
