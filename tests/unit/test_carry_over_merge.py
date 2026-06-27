from agentmem.models.extraction import (
    CarryOverEntity,
    EntityExtractChange,
)
from agentmem.pipeline.carry_over import build_next_carry_over


def test_build_next_carry_over_keeps_unchanged_and_appends_persisted():
    prev = [
        CarryOverEntity(uuid="u1", name="Acme Corp", summary="Old."),
        CarryOverEntity(uuid="u2", name="Beta Labs", summary="Beta."),
    ]
    changes = [
        EntityExtractChange(name="Acme Corp", summary="Updated.", uuid="u1"),
    ]
    persisted = [
        CarryOverEntity(uuid="u1", name="Acme Corp", summary="Updated."),
    ]
    result = build_next_carry_over(prev, changes, persisted)
    assert len(result) == 2
    assert result[0].uuid == "u2"
    assert result[1].uuid == "u1"
    assert result[1].summary == "Updated."


def test_build_next_carry_over_replaces_entity_on_uuid_update():
    prev = [
        CarryOverEntity(uuid="u1", name="Acme Corp", summary="Old."),
        CarryOverEntity(uuid="u2", name="Beta Labs", summary="Beta."),
    ]
    changes = [
        EntityExtractChange(name="Acme Corp", summary="Updated.", uuid="u1"),
    ]
    persisted = [
        CarryOverEntity(uuid="u1", name="Acme Corp", summary="Updated."),
    ]
    result = build_next_carry_over(prev, changes, persisted)
    uuids = [entity.uuid for entity in result]
    assert uuids == ["u2", "u1"]
    assert result[-1].summary == "Updated."


def test_build_next_carry_over_keeps_all_when_no_changes():
    prev = [
        CarryOverEntity(uuid="u1", name="Acme Corp", summary="Old."),
        CarryOverEntity(uuid="u2", name="Beta Labs", summary="Beta."),
    ]
    result = build_next_carry_over(prev, [], [])
    assert len(result) == 2
    assert [entity.uuid for entity in result] == ["u1", "u2"]


def test_build_next_carry_over_appends_new_entity():
    prev = [
        CarryOverEntity(uuid="u1", name="Acme Corp", summary="Old."),
    ]
    changes = [
        EntityExtractChange(name="Beta Labs", summary="New lab.", uuid=None),
    ]
    persisted = [
        CarryOverEntity(uuid="u2", name="Beta Labs", summary="New lab."),
    ]
    result = build_next_carry_over(prev, changes, persisted)
    assert len(result) == 2
    assert result[0].uuid == "u1"
    assert result[1].uuid == "u2"
    assert result[1].name == "Beta Labs"
