import json

from agentmem.models.extraction import FactExtractChange
from agentmem.pipeline.prompts.fact_classify import build_fact_classify_messages
from agentmem.pipeline.short_id import (
    CarryOverIdMapper,
    build_entity_id_mapper,
)

_ALICE = "6ccc7be1-f6d1-473f-b4e2-e3c878470edc"
_NEONCORTE = "d8eab72b-8e01-4ae5-84bb-6a9ccd0fdee0"


def test_fact_classify_prompt_uses_short_entity_ids_not_uuids():
    from agentmem.models.extraction import CarryOverEntity

    target_entities = [
        CarryOverEntity(uuid=_ALICE, name="Nikolay Russkikh", qualifier="CEO", summary="CEO"),
        CarryOverEntity(
            uuid=_NEONCORTE, name="Neoncorte Bio", qualifier="Biotech", summary="Biotech"
        ),
    ]
    entity_id_mapper = build_entity_id_mapper(target_entities)
    changes = [
        FactExtractChange(
            fact="Nikolay Russkikh is the CEO of Neoncorte Bio.",
            source_uuid=_ALICE,
            target_uuid=_NEONCORTE,
        ),
    ]
    messages = build_fact_classify_messages(
        changes=changes,
        candidates_by_change=[[]],
        id_mapper=CarryOverIdMapper(id_to_uuid={}, uuid_to_id={}),
        entity_id_mapper=entity_id_mapper,
        predicates=["WORKS_AT"],
    )
    user = messages[1].content
    changes_block = user.split("Fact changes to classify:\n", maxsplit=1)[1].split(
        "\n\n", maxsplit=1
    )[0]
    payload = json.loads(changes_block)
    assert payload[0]["source_id"] == "e1"
    assert payload[0]["target_id"] == "e2"
    assert "source_uuid" not in payload[0]
    assert "target_uuid" not in payload[0]
    assert _ALICE not in changes_block
    assert _NEONCORTE not in changes_block
