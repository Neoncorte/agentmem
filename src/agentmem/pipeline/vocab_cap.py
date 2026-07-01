"""Soft-vocabulary cap selection for classify prompts."""


def apply_vocab_cap(
        frequencies: list[tuple[str, int]],
        *,
        cap: int,
) -> list[str]:
    """Return vocabulary labels for a classify prompt.

    When distinct count is at or below ``cap``, return all labels sorted
    alphabetically. Otherwise return the top ``cap`` by usage frequency
    (ties broken alphabetically).
    """
    if not frequencies:
        return []
    if len(frequencies) <= cap:
        return sorted(label for label, _ in frequencies)
    ranked = sorted(frequencies, key=lambda item: (-item[1], item[0]))
    return [label for label, _ in ranked[:cap]]
