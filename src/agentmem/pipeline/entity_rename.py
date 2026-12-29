"""Guards that decide whether the LLM may give an existing entity another name."""

import re

from agentmem.models.extraction import (
    CarryOverEntity,
    EntityExtractChange,
)
from agentmem.pipeline.normalize import normalize_entity_name

_LEGAL_SUFFIXES = frozenset(
    "ab ag as bv co company corp corporation gmbh inc incorporated limited llc ltd nv oy plc "
    "sa sas srl".split()
)
_HONORIFICS = frozenset("dr mr mrs ms prof professor".split())
_ACRONYM_STOPWORDS = frozenset("a an and at for in of on the to".split())
_PERSON_TYPES = frozenset({"person", "people", "individual", "human"})
_PARENTHETICAL_RE = re.compile(r"\(([^)]*)\)")
_WORD_RE = re.compile(r"[^\W_]+")
_MIN_ACRONYM_LENGTH = 2
_MIN_SPELLING_VARIANT_LENGTH = 6


def _words(name: str) -> list[str]:
    # Apostrophes are dropped so that "Nisha's" stays one word.
    return _WORD_RE.findall(re.sub(r"['’]", "", name.lower()))


def _core_words(name: str) -> list[str]:
    """Words of the name without honorifics, a leading article and trailing legal forms."""
    words = _words(name)
    core = list(words)
    while len(core) > 1 and (core[0] in _HONORIFICS or core[0] == "the"):
        core.pop(0)
    while len(core) > 1 and core[-1] in _LEGAL_SUFFIXES:
        core.pop()
    return core


def _differ_by_one_letter(first: str, second: str) -> bool:
    if len(first) > len(second):
        first, second = second, first
    if len(second) - len(first) > 1:
        return False
    start = 0
    while start < len(first) and first[start] == second[start]:
        start += 1
    rest = first[start + 1 :] if len(first) == len(second) else first[start:]
    return rest == second[start + 1 :]


def _is_spelling_variant(first: list[str], second: list[str]) -> bool:
    """Same words, at most one letter apart in a long word ("Nikolai", "Nikolay").

    Words with digits must be equal: "PF-07248144" and "PF-07248145" are different things.
    """
    if len(first) != len(second):
        return False
    different = [(a, b) for a, b in zip(first, second, strict=True) if a != b]
    return len(different) <= 1 and all(
        min(len(a), len(b)) >= _MIN_SPELLING_VARIANT_LENGTH
        and (a + b).isalpha()
        and _differ_by_one_letter(a, b)
        for a, b in different
    )


def _is_acronym(short: list[str], long: list[str]) -> bool:
    if len(short) != 1 or len(long) < _MIN_ACRONYM_LENGTH:
        return False
    if len(short[0]) < _MIN_ACRONYM_LENGTH:
        return False
    all_initials = "".join(word[0] for word in long)
    main_initials = "".join(word[0] for word in long if word not in _ACRONYM_STOPWORDS)
    return short[0] in (all_initials, main_initials)


def _name_forms(name: str) -> list[str]:
    """The name without its parentheticals, plus an acronym or expansion given in them."""
    outside = _PARENTHETICAL_RE.sub(" ", name)
    outside_words = _core_words(outside)
    if not outside_words:
        return [name]
    forms = [outside]
    for inside in _PARENTHETICAL_RE.findall(name):
        inside_words = _core_words(inside)
        if _is_acronym(inside_words, outside_words) or _is_acronym(outside_words, inside_words):
            forms.append(inside)
    return forms


def _have_conflicting_parentheticals(old_name: str, new_name: str) -> bool:
    old_inside = [_words(text) for text in _PARENTHETICAL_RE.findall(old_name)]
    new_inside = [_words(text) for text in _PARENTHETICAL_RE.findall(new_name)]
    return bool(old_inside) and bool(new_inside) and old_inside != new_inside


def is_related_entity_name(old_name: str, new_name: str, *, entity_type: str | None) -> bool:
    """Tell whether two names are evidently spellings of one entity.

    True for the same words up to case, punctuation, legal form, honorific or an added
    parenthetical, for a one-letter spelling difference, for an acronym and its expansion, and, for people only, for a shorter and
    a fuller form of the name. Extra words are not enough for other types: "Illumina" and
    "Illumina sequencing" are different things.
    """
    if _have_conflicting_parentheticals(old_name, new_name):
        return False
    is_person = (entity_type or "").strip().lower() in _PERSON_TYPES
    for old_form in _name_forms(old_name):
        for new_form in _name_forms(new_name):
            old_words = _core_words(old_form)
            new_words = _core_words(new_form)
            if not old_words or not new_words:
                continue
            if "".join(old_words) == "".join(new_words):
                return True
            if _is_spelling_variant(old_words, new_words):
                return True
            if _is_acronym(old_words, new_words) or _is_acronym(new_words, old_words):
                return True
            if is_person and (set(old_words) <= set(new_words) or set(new_words) <= set(old_words)):
                return True
    return False


def names_share_word(first: str, second: str) -> bool:
    """Tell whether two names have a meaningful word in common."""
    ignored = _LEGAL_SUFFIXES | _HONORIFICS | _ACRONYM_STOPWORDS
    return bool((set(_words(first)) & set(_words(second))) - ignored)


def is_name_taken(name: str, entity_uuid: str, name_owners: dict[str, set[str]]) -> bool:
    """name_owners maps a normalized canonical name to the UUIDs of the entities that have it."""
    return bool(name_owners.get(normalize_entity_name(name), set()) - {entity_uuid})


def is_rename_allowed(
    entity_uuid: str,
    old_name: str,
    new_name: str,
    *,
    entity_type: str | None,
    name_owners: dict[str, set[str]],
) -> bool:
    """Allow a rename only to a related name that no other entity already has."""
    if normalize_entity_name(old_name) == normalize_entity_name(new_name):
        return True
    if is_name_taken(new_name, entity_uuid, name_owners):
        return False
    return is_related_entity_name(old_name, new_name, entity_type=entity_type)


def guard_extract_renames(
    changes: list[EntityExtractChange],
    carry_over_hint: list[CarryOverEntity],
    name_owners: dict[str, set[str]],
) -> tuple[list[EntityExtractChange], list[str]]:
    """Stop extract updates from giving an entity a foreign name.

    An update whose name has no word in common with the entity, or belongs to another entity,
    most likely carries a wrong id. It becomes an insert, so classification matches it against
    the graph by its own name and the entity stays untouched. When the names only overlap, the
    update keeps its target but the entity keeps its name.
    """
    hint_by_uuid = {entity.uuid: entity for entity in carry_over_hint}
    owners = {name: set(uuids) for name, uuids in name_owners.items()}
    insert_names = {
        normalize_entity_name(change.name)
        for change in changes
        if change.action == "insert" and change.name
    }
    guarded: list[EntityExtractChange] = []
    warnings: list[str] = []

    for change in changes:
        hint = hint_by_uuid.get(change.uuid or "")
        if change.action != "update" or change.name is None or hint is None:
            guarded.append(change)
            continue

        normalized = normalize_entity_name(change.name)
        if is_rename_allowed(
            hint.uuid,
            hint.name,
            change.name,
            entity_type=hint.entity_type,
            name_owners=owners,
        ):
            owners.setdefault(normalized, set()).add(hint.uuid)
            guarded.append(change)
            continue

        warning = f"Entity rename {hint.name!r} -> {change.name!r} rejected"
        if not is_name_taken(change.name, hint.uuid, owners) and names_share_word(
            hint.name, change.name
        ):
            warnings.append(f"{warning}: name kept")
            guarded.append(change.model_copy(update={"name": hint.name}))
            continue

        warnings.append(f"{warning}: classified as a separate mention")
        if normalized in insert_names:
            continue
        insert_names.add(normalized)
        guarded.append(
            EntityExtractChange(action="insert", name=change.name, qualifier=change.qualifier),
        )

    return guarded, warnings
