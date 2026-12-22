from typing import Any

from openai import AsyncOpenAI

from agentmem.clients.openrouter_retry import call_with_in_flight_retry
from agentmem.models.errors import AgentMemValidationError


class OpenAIEmbedderClient:
    """OpenAI-compatible embeddings client."""

    def __init__(
        self,
        *,
        api_key: str,
        base_url: str | None = None,
        embedding_model: str,
        embedding_dimensions: int | None = None,
        embedding_model_provider: dict[str, Any] | None = None,
    ) -> None:
        self._client = AsyncOpenAI(api_key=api_key, base_url=base_url)
        self._embedding_model = embedding_model
        self._embedding_dimensions = embedding_dimensions
        self._embedding_model_provider = embedding_model_provider

    def apply_embedding_dimensions(self, embedding_dimensions: int) -> None:
        """Set expected vector size and pass `dimensions` to the embeddings API."""
        self._embedding_dimensions = embedding_dimensions

    def _openrouter_extra_body(self, provider: dict[str, Any] | None) -> dict[str, dict[str, Any]]:
        if provider is None:
            return {}
        return {"extra_body": {"provider": provider}}

    async def embed(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        create_kwargs: dict[str, object] = {
            "model": self._embedding_model,
            "input": texts,
        }
        if self._embedding_dimensions is not None:
            create_kwargs["dimensions"] = self._embedding_dimensions
        create_kwargs.update(self._openrouter_extra_body(self._embedding_model_provider))
        response = await call_with_in_flight_retry(
            lambda: self._client.embeddings.create(**create_kwargs),
        )
        ordered = sorted(response.data, key=lambda item: item.index)
        vectors = [item.embedding for item in ordered]
        if self._embedding_dimensions is not None:
            for index, vector in enumerate(vectors):
                if len(vector) != self._embedding_dimensions:
                    raise AgentMemValidationError(
                        "Embedding API returned vector of length "
                        f"{len(vector)} for input index {index}, expected "
                        f"{self._embedding_dimensions}. Ensure embedding_dimensions "
                        "matches the model output size and the Neo4j vector index.",
                    )
        return vectors
