from agentmem.models.extraction import (
    EntityClassifyLLMItem,
    EntityClassifyLLMResponse,
    EntityExtractLLMResponse,
    FactClassifyLLMResponse,
    FactExtractLLMResponse,
)
from agentmem.models.llm_coerce import (
    is_null_sentinel,
    normalize_llm_null_sentinels,
)


def test_is_null_sentinel():
    assert is_null_sentinel("null")
    assert is_null_sentinel(" NULL ")
    assert not is_null_sentinel(None)
    assert not is_null_sentinel("nullable")
    assert not is_null_sentinel("Acme Corp")


def test_normalize_null_sentinels_on_metadata_fields_only():
    payload = {
        "entities": [
            {
                "id": "null",
                "action": "null",
                "name": "null",
                "qualifier": "Still valid.",
                "entity_type": "null",
            },
        ],
    }
    normalized = normalize_llm_null_sentinels(payload)
    item = normalized["entities"][0]
    assert item["id"] is None
    assert item["action"] is None
    assert item["entity_type"] is None
    assert item["name"] == "null"


def test_entity_extract_response_model_coerces_null_sentinels():
    response = EntityExtractLLMResponse.model_validate(
        {
            "entities": [
                {
                    "id": "null",
                    "action": "null",
                    "name": "Shuyue Zhang",
                    "qualifier": "Project Manager at Abace-Biology.",
                },
            ],
        }
    )
    assert response.entities[0].id is None
    assert response.entities[0].action is None


def test_entity_classify_response_model_rejects_null_entity_type_sentinel():
    import pytest
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        EntityClassifyLLMResponse.model_validate(
            {
                "entities": [
                    {
                        "action": "insert",
                        "id": "null",
                        "name": "Acme Corp",
                        "qualifier": "Summary.",
                        "entity_type": "null",
                    },
                ],
            }
        )


def test_entity_classify_response_model_coerces_null_id_sentinel():
    response = EntityClassifyLLMResponse.model_validate(
        {
            "entities": [
                {
                    "action": "insert",
                    "id": "null",
                    "name": "Acme Corp",
                    "qualifier": "Summary.",
                    "entity_type": "Company",
                },
            ],
        }
    )
    item = response.entities[0]
    assert item.id is None
    assert item.entity_type == "Company"


def test_fact_extract_response_model_coerces_null_sentinels():
    response = FactExtractLLMResponse.model_validate(
        {
            "facts": [
                {
                    "fact": "Alice works at Acme Corp.",
                    "source": "Alice",
                    "target": "Acme Corp",
                    "id": "null",
                },
            ],
        }
    )
    assert response.facts[0].id is None


def test_fact_classify_response_model_coerces_null_sentinels():
    response = FactClassifyLLMResponse.model_validate(
        {
            "facts": [
                {
                    "action": "insert",
                    "id": "null",
                    "fact": "Alice works at Acme Corp.",
                    "predicate": "WORKS_AT",
                },
            ],
        }
    )
    assert response.facts[0].id is None


def test_entity_classify_item_coerces_null_id_sentinel():
    item = EntityClassifyLLMItem.model_validate(
        {
            "action": "insert",
            "id": "null",
            "name": "Beta Labs",
            "qualifier": "New lab.",
            "entity_type": "Company",
        }
    )
    assert item.id is None
    assert item.entity_type == "Company"
