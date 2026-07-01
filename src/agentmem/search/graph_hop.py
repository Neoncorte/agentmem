from agentmem.models.search import (
    EntityHit,
    FactHit,
)
from dataclasses import dataclass


@dataclass(frozen=True)
class GraphHopEdge:
    fact_uuid: str
    seed_entity_uuid: str
    source_chunk_uuids: list[str]


def select_graph_seeds(
        entity_hits: list[EntityHit],
        *,
        graph_hop_seed_k: int,
        limit: int,
) -> list[str]:
    if graph_hop_seed_k == 0:
        return []
    effective_k = min(graph_hop_seed_k, limit)
    return [hit.entity.uuid for hit in entity_hits[:effective_k]]


def compute_graph_edge_weights(
        edges: list[GraphHopEdge],
        *,
        fact_scores: dict[str, float],
        seed_scores: dict[str, float],
) -> list[tuple[GraphHopEdge, float]]:
    weighted: list[tuple[GraphHopEdge, float]] = []
    for edge in edges:
        if edge.fact_uuid in fact_scores:
            weight = fact_scores[edge.fact_uuid]
        else:
            weight = seed_scores.get(edge.seed_entity_uuid, 0.0)
        weighted.append((edge, weight))

    best_by_fact: dict[str, tuple[GraphHopEdge, float]] = {}
    for edge, weight in weighted:
        existing = best_by_fact.get(edge.fact_uuid)
        if existing is None or weight > existing[1] or (
                weight == existing[1]
                and edge.seed_entity_uuid < existing[0].seed_entity_uuid
        ):
            best_by_fact[edge.fact_uuid] = (edge, weight)

    collapsed = list(best_by_fact.values())
    collapsed.sort(key=lambda item: (-item[1], item[0].fact_uuid))
    return collapsed


def merge_graph_facts(
        hybrid_facts: list[FactHit],
        graph_hydrated: list[FactHit],
        *,
        edge_weights: dict[str, float],
) -> list[FactHit]:
    by_uuid: dict[str, FactHit] = {fact.fact_uuid: fact for fact in hybrid_facts}
    for graph_fact in graph_hydrated:
        if graph_fact.fact_uuid in by_uuid:
            continue
        weight = edge_weights.get(graph_fact.fact_uuid, 0.0)
        matched_via = list(dict.fromkeys(graph_fact.matched_via + ["graph_hop"]))
        by_uuid[graph_fact.fact_uuid] = graph_fact.model_copy(
            update={"score": weight, "matched_via": matched_via},
        )
    merged = list(by_uuid.values())
    merged.sort(key=lambda fact: fact.score, reverse=True)
    return merged
