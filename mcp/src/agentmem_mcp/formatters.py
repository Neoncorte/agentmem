"""Markdown formatters for MCP tool responses."""

from __future__ import annotations

from agentmem.models.read import (
    ChunkDetail,
    DocumentWithContent,
    EntityWithFacts,
    FactWithProvenance,
)
from agentmem.models.search import (
    EntityHit,
    FactHit,
    SearchResults,
)


def _entity_label(name: str, qualifier: str) -> str:
    if qualifier.strip():
        return f"{name} ({qualifier})"
    return name


def format_entity_summary(entity: EntityWithFacts) -> str:
    lines = [
        f"# Entity: {_entity_label(entity.canonical_name, entity.qualifier)}",
        "",
        f"- **UUID:** `{entity.uuid}`",
    ]
    if entity.entity_type:
        lines.append(f"- **Type:** {entity.entity_type}")
    if entity.aliases:
        lines.append(f"- **Aliases:** {', '.join(entity.aliases)}")
    if entity.summary:
        lines.extend(["", "## Summary", "", entity.summary])
    if entity.facts:
        lines.extend(["", "## Facts", ""])
        for fact in entity.facts:
            source = _entity_label(
                fact.source_entity.canonical_name,
                fact.source_entity.qualifier,
            )
            target = _entity_label(
                fact.target_entity.canonical_name,
                fact.target_entity.qualifier,
            )
            lines.append(
                f"- `{fact.fact_uuid}` **{fact.predicate}** — {fact.fact} " f"({source} → {target})"
            )
    return "\n".join(lines)


def format_fact_detail(fact: FactWithProvenance) -> str:
    lines = [
        f"# Fact: {fact.fact}",
        "",
        f"- **UUID:** `{fact.fact_uuid}`",
        f"- **Predicate:** {fact.predicate}",
        f"- **Source entity:** {_entity_label(fact.source_entity.canonical_name, fact.source_entity.qualifier)} "
        f"(`{fact.source_entity.uuid}`)",
        f"- **Target entity:** {_entity_label(fact.target_entity.canonical_name, fact.target_entity.qualifier)} "
        f"(`{fact.target_entity.uuid}`)",
        f"- **Created at:** {fact.created_at.isoformat()}",
    ]
    if fact.source_citations:
        lines.extend(["", "## Source citations", ""])
        for citation in fact.source_citations:
            title = citation.document_title or "(untitled)"
            lines.append(
                f"- `{citation.chunk_uuid}` **{title}** "
                f"({citation.label}, chunk {citation.chunk_index + 1}/{citation.chunk_total})"
            )
    return "\n".join(lines)


def format_chunk_detail(chunk: ChunkDetail) -> str:
    doc = chunk.document
    title = doc.document_title or "(untitled)"
    lines = [
        f"# Chunk: {chunk.label}",
        "",
        f"- **UUID:** `{chunk.chunk_uuid}`",
        f"- **Index:** {chunk.chunk_index + 1}/{chunk.chunk_total}",
        f"- **Document:** {title} (`{doc.document_uuid}`)",
        f"- **Source type:** {doc.source_type}",
    ]
    if doc.source_actor:
        lines.append(f"- **Source actor:** {doc.source_actor}")
    lines.extend(["", "## Content", "", chunk.content])
    return "\n".join(lines)


def format_document_detail(document: DocumentWithContent) -> str:
    title = document.title or "(untitled)"
    lines = [
        f"# Document: {title}",
        "",
        f"- **UUID:** `{document.uuid}`",
        f"- **Content type:** {document.content_type.value}",
        f"- **Source type:** {document.source_type.value}",
        f"- **Ingested at:** {document.ingested_at.isoformat()}",
        f"- **Reference time:** {document.reference_time.isoformat()}",
        f"- **Chunk count:** {document.chunk_count}",
    ]
    if document.source_actor:
        lines.append(f"- **Source actor:** {document.source_actor}")
    if document.metadata:
        lines.extend(["", "## Metadata", ""])
        for key, value in sorted(document.metadata.items()):
            lines.append(f"- **{key}:** {value}")
    lines.extend(["", "## Content", "", document.content or "_(empty)_"])
    return "\n".join(lines)


def _format_entity_hit(hit: EntityHit) -> list[str]:
    entity = hit.entity
    label = _entity_label(entity.canonical_name, entity.qualifier)
    lines = [f"- `{entity.uuid}` **{label}** — score {hit.score:.3f}"]
    if entity.entity_type:
        lines.append(f"  - type: {entity.entity_type}")
    if entity.summary:
        lines.append(f"  - {entity.summary}")
    if hit.matched_via:
        lines.append(f"  - matched via: {', '.join(hit.matched_via)}")
    return lines


def _format_fact_hit(hit: FactHit) -> list[str]:
    source = _entity_label(hit.source_entity.canonical_name, hit.source_entity.qualifier)
    target = _entity_label(hit.target_entity.canonical_name, hit.target_entity.qualifier)
    lines = [
        f"- `{hit.fact_uuid}` **{hit.predicate}** — {hit.fact} — score {hit.score:.3f}",
        f"  - {source} → {target}",
    ]
    if hit.matched_via:
        lines.append(f"  - matched via: {', '.join(hit.matched_via)}")
    if hit.source_chunk is not None:
        citation = hit.source_chunk.citation
        title = citation.document_title or "(untitled)"
        lines.append(f"  - source chunk: `{citation.chunk_uuid}` ({title}, {citation.label})")
    return lines


def _format_chunk_hit(hit) -> list[str]:
    citation = hit.citation
    title = citation.document_title or "(untitled)"
    snippet = hit.snippet or hit.content
    lines = [
        f"- `{hit.chunk_uuid}` **{title}** — score {hit.score:.3f}",
        f"  - {citation.label} (chunk {citation.chunk_index + 1}/{citation.chunk_total})",
        f"  - {snippet}",
    ]
    if hit.matched_via:
        lines.append(f"  - matched via: {', '.join(hit.matched_via)}")
    return lines


def format_search_results_markdown(results: SearchResults) -> str:
    lines = [
        "# Knowledge base search results",
        "",
        f"- latency: {results.latency_ms:.0f} ms",
        f"- total candidates: {results.total_candidates}",
        "",
    ]

    if results.entities:
        lines.extend(["## Entities", ""])
        for hit in results.entities:
            lines.extend(_format_entity_hit(hit))
        lines.append("")

    if results.facts:
        lines.extend(["## Facts", ""])
        for hit in results.facts:
            lines.extend(_format_fact_hit(hit))
        lines.append("")

    if results.chunks:
        lines.extend(["## Chunks", ""])
        for hit in results.chunks:
            lines.extend(_format_chunk_hit(hit))
        lines.append("")

    if not results.entities and not results.facts and not results.chunks:
        lines.append("_No results._")

    return "\n".join(lines).rstrip()
