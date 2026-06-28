import re

from agentmem.pipeline.normalize import normalize_entity_name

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
