# Extending

> Inject custom LLM and embedding clients via protocols.

## Summary

Ingest and search depend on `LLMClient` and `EmbedderClient` (`src/agentmem/clients/protocols.py`). The library ships OpenAI-compatible implementations; tests use replay implementations. You can supply any object that matches the protocol.

## Design decisions

- **Transport only.** Clients do not contain extraction prompts or graph logic.
- **Two LLM models.** `model` is used for structured JSON (`complete_json`); `small_llm_model` is used for the text chunker (`complete_text`). Both must be non-empty on `OpenAIJsonObjectClient`.
- **Dimensions alignment.** `create_knowledge_base` calls `apply_embedding_dimensions` when present so Neo4j vector indexes and the embeddings API stay in sync.

## How it works

```python
from typing import Protocol
from pydantic import BaseModel

class LLMClient(Protocol):
    @property
    def model(self) -> str: ...

    @property
    def small_llm_model(self) -> str: ...

    async def complete_json[T: BaseModel](
        self, messages: list[ChatMessage], response_model: type[T], *, max_tokens: int | None = None,
    ) -> T: ...

    async def complete_text(
        self, messages: list[ChatMessage], *, max_tokens: int | None = None,
    ) -> str: ...

class EmbedderClient(Protocol):
    async def embed(self, texts: list[str]) -> list[list[float]]: ...
```

`ChatMessage` is defined next to the protocols (`role`: `system` | `user` | `assistant`).

### Built-in clients

| Class | Module | Role |
|-------|--------|------|
| `OpenAIJsonObjectClient` | `src/agentmem/clients/openai_llm.py` | Chat completions with JSON object / schema; retries `LLM_MAX_RETRIES` |
| `OpenAIEmbedderClient` | `src/agentmem/clients/openai_embedder.py` | Embeddings API; optional `embedding_dimensions` and OpenRouter `provider` extra |

Both accept `api_key`, optional `base_url`, and optional provider routing dicts for OpenRouter.

### Tests

Replay: `tests/testutils/replay_llm.py`, `tests/testutils/replay_embedder.py`. Do not hand-write embedding vectors or LLM JSON in tests — record fixtures instead ([testing](testing.md)).

## Invariants and constraints

1. `embed()` return length must match `embedding_dimensions` when that value is set (`OpenAIEmbedderClient` raises `AgentMemValidationError` on mismatch).
2. `complete_json` must return an instance of the requested Pydantic `response_model`.
3. Custom clients used in pytest still go through the same ingest/search code paths.

## Related

- [Usage guide](../user/usage-guide.md)
- [Setup](setup.md)
- `src/agentmem/clients/protocols.py`
- `tests/unit/test_openai_llm_client.py`
- `tests/unit/test_public_exports.py`
