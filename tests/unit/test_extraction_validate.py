from agentmem.pipeline.validate import (
    endpoint_in_fact,
    is_screaming_snake_case,
)


def test_endpoint_in_fact_requires_all_name_tokens():
    assert endpoint_in_fact("Dr. Oh-Jin Park", "Dr. Oh-Jin Park leads Lignum Inc.")
    assert not endpoint_in_fact("Dr. Oh-Jin Park", "Oh-Jin leads the company.")


def test_is_screaming_snake_case():
    assert is_screaming_snake_case("WORKS_AT")
    assert not is_screaming_snake_case("works_at")
    assert not is_screaming_snake_case("WORKS-AT")
