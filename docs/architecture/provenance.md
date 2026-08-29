# Provenance

> Explicit document source descriptors and fact→chunk citations.

## Summary

The library does not infer speakers from document text. Callers pass `source_type` and optional `source_actor` on ingest. Search and read APIs expose that metadata as `SourceCitation`. Facts store provenance as `source_chunk_uuids` on `RELATES_TO`.

## Design decisions

- **First-class fields on `Document`**, not only `metadata`. Thread/session grouping belongs in `metadata` + `index_keys`.
- **Required actor for conversational types.** `user_message`, `agent_message`, and `agent_document` must have a non-empty `source_actor` (`validate_source_actor` in `src/agentmem/models/common.py`).
- **Citations are computed at read/search time** from document + chunk (`src/agentmem/search/citation.py`), not stored as a separate node.

## How it works

`SourceType` (`src/agentmem/models/enums.py`): `file`, `user_message`, `agent_message`, `agent_document`.

Citation labels (`format_source_citation`):

| `source_type` | Label pattern |
|---------------|----------------|
| `file` | `{title or uuid}[, part N of M]` |
| `user_message` | `User {source_actor}[, part N of M]` |
| `agent_message` | `Agent {source_actor}[, part N of M]` |
| `agent_document` | `Agent {source_actor} document[, part N of M]` |

`part N of M` is included when the document has more than one chunk.

On search, `ChunkHit.citation` and `FactHit.source_chunk.citation` carry the same shape (`src/agentmem/models/search.py` — `SourceCitation`). `get_fact` returns `source_citations: list[SourceCitation]`. `get_chunk` uses `label` plus a nested `DocumentReference`.

Delete cascade: facts citing only deleted chunks are removed; remaining facts drop those UUIDs from `source_chunk_uuids` (`src/agentmem/graph/documents.py`).

## Invariants and constraints

1. Missing `source_actor` for required types → `AgentMemValidationError` before any graph write.
2. Every persisted `RELATES_TO` has at least one source chunk UUID.
3. Document metadata is not copied onto facts.
4. Dialog parsing (“`User: hello`”) is out of scope — harness must split turns before `add_document`.

## Configuration

None.

## Related

- [Data model](data-model.md)
- [Search](search.md)
- [Usage guide](../user/usage-guide.md)
- `tests/integration/test_ingest_persist_provenance.py`
- `tests/integration/test_read_api.py`
