import pytest

from agentmem.models.enums import (
    ContentType,
    SourceType,
)
from agentmem.pipeline import ingest as ingest_module
from agentmem.pipeline.entity_extract_hint import (
    build_entity_extract_carry_over_hint,
    search_entity_extract_hint,
)
from agentmem.pipeline.normalize import normalize_content
from tests.helpers import (
    REFERENCE_TIME,
    load_document,
)


@pytest.mark.integration
async def test_entity_extract_hint_search_warm_graph(
        knowledge_base,
        tenant_id,
        neo4j_driver,
        replay_embedder,
):
    await knowledge_base.add_document(
        load_document("company_info.json"),
        tenant_id=tenant_id,
        content_type=ContentType.JSON,
        source_type=SourceType.FILE,
        reference_time=REFERENCE_TIME,
    )

    chunk_text = load_document("lignum_followup.md")
    async with neo4j_driver.session() as session:
        hits = await search_entity_extract_hint(
            session,
            tenant_id=tenant_id,
            chunk_text=chunk_text,
            embedder_client=replay_embedder,
        )

    assert hits
    names = {hit.entity.canonical_name for hit in hits}
    assert "Dr. Oh-Jin Park" in names or "3PLINK International" in names
    assert len(hits) <= 10


@pytest.mark.integration
async def test_classify_receives_insert_changes_only_not_carry_over_hint(
        knowledge_base,
        tenant_id,
        monkeypatch,
):
    hints: list[list] = []
    classify_calls: list[dict] = []

    original_hint = build_entity_extract_carry_over_hint

    def _recording_hint(prev_chunk_entities, search_hits):
        hint = original_hint(prev_chunk_entities, search_hits)
        hints.append(hint)
        return hint

    original_classify = ingest_module.classify_entities_from_chunk

    async def _recording_classify(**kwargs):
        classify_calls.append(dict(kwargs))
        return await original_classify(**kwargs)

    monkeypatch.setattr(
        "agentmem.pipeline.extract_entities.build_entity_extract_carry_over_hint",
        _recording_hint,
    )
    monkeypatch.setattr(
        ingest_module,
        "classify_entities_from_chunk",
        _recording_classify,
    )

    await knowledge_base.add_document(
        load_document("company_info.json"),
        tenant_id=tenant_id,
        content_type=ContentType.JSON,
        source_type=SourceType.FILE,
        reference_time=REFERENCE_TIME,
    )
    offset = len(hints)

    followup = load_document("lignum_followup.md")
    await knowledge_base.add_document(
        followup,
        tenant_id=tenant_id,
        content_type=ContentType.MARKDOWN,
        source_type=SourceType.FILE,
        reference_time=REFERENCE_TIME,
    )

    doc2_hints = hints[offset:]
    doc2_classify_calls = classify_calls[offset:]
    assert doc2_hints
    assert doc2_classify_calls
    assert len(doc2_hints[0]) > 0
    assert "prev_chunk_entities" not in doc2_classify_calls[0]
    assert all(
        change.action == "insert"
        for change in doc2_classify_calls[0]["insert_changes"]
    )


@pytest.mark.integration
async def test_entity_extract_hint_carry_over_includes_graph_entities(
        knowledge_base,
        tenant_id,
        neo4j_driver,
        replay_embedder,
):
    await knowledge_base.add_document(
        load_document("company_info.json"),
        tenant_id=tenant_id,
        content_type=ContentType.JSON,
        source_type=SourceType.FILE,
        reference_time=REFERENCE_TIME,
    )

    chunk_text = normalize_content(
        load_document("lignum_followup.md"),
        ContentType.MARKDOWN,
    )
    async with neo4j_driver.session() as session:
        hits = await search_entity_extract_hint(
            session,
            tenant_id=tenant_id,
            chunk_text=chunk_text,
            embedder_client=replay_embedder,
        )
        hint = build_entity_extract_carry_over_hint([], hits)

    assert hint
    hint_names = {entity.name for entity in hint}
    assert "Dr. Oh-Jin Park" in hint_names or "3PLINK International" in hint_names
    assert all(entity.uuid for entity in hint)
