import agentmem
from agentmem.models import (
    ChunkDetail,
    DocumentWithContent,
    EntityWithFacts,
    FactWithProvenance,
)


def test_graph_store_is_not_a_public_export():
    assert "GraphStore" not in agentmem.__all__
    assert not hasattr(agentmem, "GraphStore")


def test_read_models_are_exported_from_agentmem_models():
    assert EntityWithFacts.__name__ == "EntityWithFacts"
    assert FactWithProvenance.__name__ == "FactWithProvenance"
    assert ChunkDetail.__name__ == "ChunkDetail"
    assert DocumentWithContent.__name__ == "DocumentWithContent"
