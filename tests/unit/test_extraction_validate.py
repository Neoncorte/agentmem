from agentmem.models.extraction import ExtractedFact
from agentmem.pipeline.validate import (
    endpoint_in_fact,
    is_screaming_snake_case,
    validate_extracted_fact,
)


def test_validate_fact_normalizes_lowercase_predicate():
    entity_names = ["Alice", "Acme Corp"]
    fact = ExtractedFact(
        source_name="Alice",
        target_name="Acme Corp",
        predicate="works_at",
        fact="Alice works at Acme Corp as engineer.",
    )
    predicate, reason = validate_extracted_fact(fact, entity_names, "chunk")
    assert reason is None
    assert predicate == "WORKS_AT"


def test_validate_fact_rejects_short_text_and_missing_endpoints():
    entity_names = ["Bob"]
    short = ExtractedFact(
        source_name="Bob",
        target_name="Bob",
        predicate="ROLE",
        fact="short",
    )
    _, reason = validate_extracted_fact(short, entity_names, "chunk")
    assert reason is not None

    missing = ExtractedFact(
        source_name="Bob",
        target_name="Unknown",
        predicate="KNOWS",
        fact="Bob knows someone at the office today.",
    )
    _, reason = validate_extracted_fact(missing, entity_names, "chunk")
    assert reason is not None


def test_endpoint_in_fact_requires_all_name_tokens():
    assert endpoint_in_fact("Dr. Oh-Jin Park", "Dr. Oh-Jin Park leads Lignum Inc.")
    assert not endpoint_in_fact("Dr. Oh-Jin Park", "Oh-Jin leads the company.")


def test_is_screaming_snake_case():
    assert is_screaming_snake_case("WORKS_AT")
    assert not is_screaming_snake_case("works_at")
    assert not is_screaming_snake_case("WORKS-AT")
