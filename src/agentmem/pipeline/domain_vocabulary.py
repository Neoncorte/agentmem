"""Domain vocabulary helpers for classify merge and extract prompt hints."""


def predicate_to_extract_hint_label(predicate: str) -> str:
    """Render a SCREAMING_SNAKE_CASE predicate as human-readable extract hint text."""
    words = [word for word in predicate.strip().lower().split("_") if word]
    if not words:
        return predicate
    return " ".join([words[0].capitalize(), *words[1:]])


def format_predicates_for_extract_hint(predicates: list[str]) -> str:
    return ", ".join(predicate_to_extract_hint_label(predicate) for predicate in predicates)


def merge_recommended_vocab(
        recommended: list[str],
        graph_vocab: list[str],
) -> list[str]:
    """Return recommended labels first, then graph labels without exact duplicates."""
    return list(dict.fromkeys([*recommended, *graph_vocab]))
