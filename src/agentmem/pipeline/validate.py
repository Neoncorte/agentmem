import re

from agentmem.config import (
    MAX_ENTITY_SUMMARY_LENGTH,
    MIN_FACT_LENGTH,
)
from agentmem.models.extraction import (
    ExtractedEntity,
    ExtractedFact,
)
from agentmem.pipeline.normalize import (
    normalize_entity_name,
    normalize_predicate,
)

_SCREAMING_SNAKE_RE = re.compile(r"^[A-Z][A-Z0-9_]*$")


def is_screaming_snake_case(predicate: str) -> bool:
    return bool(_SCREAMING_SNAKE_RE.match(predicate))


def endpoint_in_fact(name: str, fact_text: str) -> bool:
    normalized_name = normalize_entity_name(name)
    normalized_fact = normalize_entity_name(fact_text)
    if not normalized_name:
        return False
    tokens = normalized_name.split()
    return all(token in normalized_fact for token in tokens)


def validate_extracted_entity(entity: ExtractedEntity) -> str | None:
    summary = entity.summary.strip()
    if not summary:
        return f"Entity {entity.name!r} rejected: empty summary"
    if len(summary) > MAX_ENTITY_SUMMARY_LENGTH:
        return (
            f"Entity {entity.name!r} rejected: summary length {len(summary)} "
            f"exceeds {MAX_ENTITY_SUMMARY_LENGTH}"
        )
    return None


def validate_extracted_fact(
        fact: ExtractedFact,
        entities: list[ExtractedEntity],
        chunk_text: str,
) -> tuple[str, str | None]:
    del chunk_text

    normalized_predicate = normalize_predicate(fact.predicate)
    if not normalized_predicate:
        return normalized_predicate, f"Fact rejected: empty predicate for {fact.fact!r}"

    if not is_screaming_snake_case(normalized_predicate):
        return normalized_predicate, (
            f"Fact rejected: predicate {fact.predicate!r} is not SCREAMING_SNAKE_CASE "
            f"after normalization ({normalized_predicate!r})"
        )

    if len(fact.fact.strip()) < MIN_FACT_LENGTH:
        return normalized_predicate, (
            f"Fact rejected: fact text too short (min {MIN_FACT_LENGTH} chars): {fact.fact!r}"
        )

    entity_names = {normalize_entity_name(entity.name) for entity in entities}
    source_norm = normalize_entity_name(fact.source_name)
    target_norm = normalize_entity_name(fact.target_name)
    if source_norm not in entity_names:
        return normalized_predicate, (
            f"Fact rejected: source_name {fact.source_name!r} not in extracted entities"
        )
    if target_norm not in entity_names:
        return normalized_predicate, (
            f"Fact rejected: target_name {fact.target_name!r} not in extracted entities"
        )

    if not endpoint_in_fact(fact.source_name, fact.fact):
        return normalized_predicate, (
            f"Fact rejected: source_name {fact.source_name!r} not found in fact text"
        )
    if source_norm != target_norm and not endpoint_in_fact(fact.target_name, fact.fact):
        return normalized_predicate, (
            f"Fact rejected: target_name {fact.target_name!r} not found in fact text"
        )

    return normalized_predicate, None
