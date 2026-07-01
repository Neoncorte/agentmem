from agentmem.config import GRAPH_HOP_MAX_EDGES
from agentmem.models.search import (
    EntityHit,
    EntitySummary,
    FactHit,
    SourceCitation,
)
from agentmem.search.graph_hop import (
    GraphHopEdge,
    compute_graph_edge_weights,
    merge_graph_facts,
    select_graph_seeds,
)


def _entity_hit(uuid: str, score: float) -> EntityHit:
    return EntityHit(
        entity=EntitySummary(uuid=uuid, canonical_name=uuid),
        score=score,
        matched_via=["fulltext"],
    )


def _fact_hit(uuid: str, score: float) -> FactHit:
    citation = SourceCitation(
        document_uuid="doc-1",
        document_title="Title",
        source_type="file",
        source_actor=None,
        chunk_uuid="chunk-1",
        chunk_index=0,
        chunk_total=1,
        label="chunk-1",
    )
    entity = EntitySummary(uuid="entity-1", canonical_name="Entity")
    return FactHit(
        fact_uuid=uuid,
        fact=f"fact {uuid}",
        predicate="REL",
        source_entity=entity,
        target_entity=entity,
        score=score,
        matched_via=["fulltext"],
        source=citation,
    )


def test_select_graph_seeds_respects_effective_k():
    hits = [_entity_hit("e1", 0.1), _entity_hit("e2", 0.09), _entity_hit("e3", 0.08)]
    assert select_graph_seeds(hits, graph_hop_seed_k=3, limit=2) == ["e1", "e2"]


def test_select_graph_seeds_returns_empty_when_disabled():
    hits = [_entity_hit("e1", 0.1)]
    assert select_graph_seeds(hits, graph_hop_seed_k=0, limit=5) == []


def test_compute_graph_edge_weights_prefers_hybrid_fact_score():
    edges = [
        GraphHopEdge("fact-a", "seed-1", ["chunk-1"]),
        GraphHopEdge("fact-b", "seed-1", ["chunk-1"]),
    ]
    weighted = compute_graph_edge_weights(
        edges,
        fact_scores={"fact-a": 0.05},
        seed_scores={"seed-1": 0.02},
    )
    weights = {edge.fact_uuid: weight for edge, weight in weighted}
    assert weights["fact-a"] == 0.05
    assert weights["fact-b"] == 0.02


def test_compute_graph_edge_weights_dedupes_and_sorts_by_weight():
    edges = [
        GraphHopEdge("fact-z", "seed-1", ["chunk-1"]),
        GraphHopEdge("fact-z", "seed-2", ["chunk-1"]),
        GraphHopEdge("fact-a", "seed-1", ["chunk-1"]),
    ]
    weighted = compute_graph_edge_weights(
        edges,
        fact_scores={},
        seed_scores={"seed-1": 0.03, "seed-2": 0.04},
    )
    assert [edge.fact_uuid for edge, _ in weighted] == ["fact-z", "fact-a"]
    assert weighted[0][1] == 0.04


def test_merge_graph_facts_preserves_hybrid_and_adds_graph_only():
    hybrid = [_fact_hit("fact-a", 0.05)]
    graph_only = [_fact_hit("fact-b", 0.0)]
    merged = merge_graph_facts(
        hybrid,
        graph_only,
        edge_weights={"fact-b": 0.02},
    )
    by_uuid = {fact.fact_uuid: fact for fact in merged}
    assert by_uuid["fact-a"].score == 0.05
    assert by_uuid["fact-b"].score == 0.02
    assert "graph_hop" in by_uuid["fact-b"].matched_via


def test_graph_hop_max_edges_constant():
    assert GRAPH_HOP_MAX_EDGES == 25
