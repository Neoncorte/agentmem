import pytest

from agentmem.models.extraction import (
    CarryOverEntity,
    EntityExtractChange,
)
from agentmem.pipeline.entity_rename import (
    guard_extract_renames,
    is_related_entity_name,
)


def _entity(uuid: str, name: str, entity_type: str = "Company") -> CarryOverEntity:
    return CarryOverEntity(
        uuid=uuid,
        name=name,
        qualifier=f"{name} qualifier.",
        summary="",
        entity_type=entity_type,
    )


def _update(uuid: str, name: str | None, qualifier: str | None = "New.") -> EntityExtractChange:
    return EntityExtractChange(action="update", uuid=uuid, name=name, qualifier=qualifier)


@pytest.mark.parametrize(
    ("old_name", "new_name", "entity_type"),
    [
        ("Pfizer", "Pfizer Inc.", "Company"),
        ("Merck Millipore", "Merck-Millipore", "Company"),
        ("Nikolai Russkikh", "Nikolay Russkikh", "Person"),
        ("Dr. Sven K. Weber", "Sven K. Weber", "Person"),
        ("Weber", "Dr. Sven K. Weber", "Person"),
        ("MIT", "Massachusetts Institute of Technology", "Organization"),
        ("National Institutes of Health (NIH)", "NIH", "Organization"),
        ("Research Council of Norway", "Research Council of Norway (NFR)", "Organization"),
    ],
)
def test_related_names(old_name, new_name, entity_type):
    assert is_related_entity_name(old_name, new_name, entity_type=entity_type)
    assert is_related_entity_name(new_name, old_name, entity_type=entity_type)


@pytest.mark.parametrize(
    ("old_name", "new_name", "entity_type"),
    [
        ("Pfizer", "Eli Lilly", "Company"),
        ("AstraZeneca", "Bristol Myers Squibb", "Company"),
        ("Dan Healy", "Dr. Sahara Bhanot", "Person"),
        ("PF-07248144", "PF-07248145", "Product"),
        ("ESMO", "EMA", "Organization"),
        ("Illumina", "Illumina sequencing", "Company"),
        ("Bayer", "Bayer CropScience", "Company"),
        ("Cambridge (UK)", "Cambridge (MA)", "Location"),
    ],
)
def test_unrelated_names(old_name, new_name, entity_type):
    assert not is_related_entity_name(old_name, new_name, entity_type=entity_type)


def test_guard_turns_foreign_name_into_insert():
    changes, warnings = guard_extract_renames(
        [_update("u1", "Eli Lilly")],
        [_entity("u1", "Pfizer")],
        {},
    )
    assert changes == [EntityExtractChange(action="insert", name="Eli Lilly", qualifier="New.")]
    assert len(warnings) == 1


def test_guard_does_not_duplicate_an_existing_insert():
    insert = EntityExtractChange(action="insert", name="eli lilly", qualifier="Pharma.")
    changes, _ = guard_extract_renames(
        [_update("u1", "Eli Lilly"), insert],
        [_entity("u1", "Pfizer")],
        {},
    )
    assert changes == [insert]


def test_guard_keeps_name_when_names_only_overlap():
    changes, warnings = guard_extract_renames(
        [_update("u1", "Illumina sequencing")],
        [_entity("u1", "Illumina")],
        {},
    )
    assert changes == [_update("u1", "Illumina")]
    assert len(warnings) == 1


def test_guard_sends_taken_name_to_classification():
    changes, _ = guard_extract_renames(
        [_update("u2", "Selin Kara")],
        [_entity("u2", "Kara", "Person")],
        {"selin kara": {"u1"}},
    )
    assert [(change.action, change.name) for change in changes] == [("insert", "Selin Kara")]


def test_guard_lets_only_one_entity_take_a_name_in_a_chunk():
    changes, _ = guard_extract_renames(
        [_update("u1", "Selin Kara"), _update("u2", "Selin Kara")],
        [_entity("u1", "Kara", "Person"), _entity("u2", "Selin", "Person")],
        {},
    )
    assert [change.action for change in changes] == ["update", "insert"]


def test_guard_passes_related_and_nameless_updates():
    updates = [_update("u1", "Pfizer Inc."), _update("u2", None)]
    changes, warnings = guard_extract_renames(
        updates,
        [_entity("u1", "Pfizer"), _entity("u2", "Merck")],
        {},
    )
    assert changes == updates
    assert not warnings
