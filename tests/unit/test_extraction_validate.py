from agentmem.pipeline.validate import (
    endpoint_in_fact,
    endpoints_in_same_group,
    is_screaming_snake_case,
)


def test_endpoint_in_fact_requires_all_name_tokens():
    assert endpoint_in_fact("Dr. Oh-Jin Park", "Dr. Oh-Jin Park leads Lignum Inc.")
    assert not endpoint_in_fact("Dr. Oh-Jin Park", "Oh-Jin leads the company.")


def test_endpoints_in_same_group_accepts_exact_and_inverted():
    assert endpoints_in_same_group("a", "b", "a", "b")
    assert endpoints_in_same_group("a", "b", "b", "a")
    assert not endpoints_in_same_group("a", "b", "a", "c")
    assert endpoints_in_same_group("a", "a", "a", "a")


def test_is_screaming_snake_case():
    assert is_screaming_snake_case("WORKS_AT")
    assert not is_screaming_snake_case("works_at")
    assert not is_screaming_snake_case("WORKS-AT")
