import pytest
from pydantic import ValidationError

from agentmem.models.fact import FactCreate


def test_fact_create_requires_non_empty_provenance():
    with pytest.raises(ValidationError, match="source_chunk_uuids"):
        FactCreate(
            source_entity_uuid="e1",
            target_entity_uuid="e2",
            predicate="knows",
            fact="Alice knows Bob",
            source_chunk_uuids=[],
        )


def test_fact_create_rejects_blank_chunk_uuids():
    with pytest.raises(ValidationError, match="source_chunk_uuids"):
        FactCreate(
            source_entity_uuid="e1",
            target_entity_uuid="e2",
            predicate="knows",
            fact="Alice knows Bob",
            source_chunk_uuids=["", "  "],
        )


def test_fact_create_accepts_valid_provenance():
    fact = FactCreate(
        source_entity_uuid="e1",
        target_entity_uuid="e2",
        predicate="knows",
        fact="Alice knows Bob",
        source_chunk_uuids=["chunk-uuid-1"],
    )
    assert fact.source_chunk_uuids == ["chunk-uuid-1"]
