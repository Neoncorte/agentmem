from agentmem.models.extraction import CarryOverEntity


def split_target_entities_for_fact_prompt(
        target_entities: list[CarryOverEntity],
        *,
        prev_chunk_entities: list[CarryOverEntity],
        graph_similar_entities: list[CarryOverEntity],
        extract_unchanged_uuids: frozenset[str],
) -> tuple[list[CarryOverEntity], list[CarryOverEntity], list[CarryOverEntity]]:
    prev_uuids = {entity.uuid for entity in prev_chunk_entities}
    graph_uuids = {entity.uuid for entity in graph_similar_entities}

    this_chunk: list[CarryOverEntity] = []
    from_prev: list[CarryOverEntity] = []
    from_graph: list[CarryOverEntity] = []

    for entity in target_entities:
        if entity.uuid in prev_uuids and entity.uuid in extract_unchanged_uuids:
            from_prev.append(entity)
        elif entity.uuid in graph_uuids and entity.uuid in extract_unchanged_uuids:
            from_graph.append(entity)
        else:
            this_chunk.append(entity)

    return this_chunk, from_prev, from_graph
