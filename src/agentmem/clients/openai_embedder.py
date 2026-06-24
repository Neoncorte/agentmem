from openai import AsyncOpenAI


class OpenAIEmbedderClient:
    """OpenAI-compatible embeddings client."""

    def __init__(
            self,
            *,
            api_key: str,
            base_url: str | None = None,
            embedding_model: str,
    ) -> None:
        self._client = AsyncOpenAI(api_key=api_key, base_url=base_url)
        self._embedding_model = embedding_model

    async def embed(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        response = await self._client.embeddings.create(
            model=self._embedding_model,
            input=texts,
        )
        ordered = sorted(response.data, key=lambda item: item.index)
        return [item.embedding for item in ordered]
