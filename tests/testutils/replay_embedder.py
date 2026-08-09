from agentmem.clients.protocols import EmbedderClient
from tests.testutils.replay import (
    fingerprint_request,
    fixture_miss_message,
    fixture_mode,
    load_fixture,
    save_fixture,
)


class ReplayEmbedderClient:
    """Fingerprint-based embedder client for record/replay tests."""

    def __init__(self, live_client: EmbedderClient, *, embedding_model: str) -> None:
        self._live_client = live_client
        self._embedding_model = embedding_model

    def apply_embedding_dimensions(self, embedding_dimensions: int) -> None:
        apply = getattr(self._live_client, "apply_embedding_dimensions", None)
        if callable(apply):
            apply(embedding_dimensions)

    async def embed(self, texts: list[str]) -> list[list[float]]:
        payload = {"texts": texts}
        fingerprint = fingerprint_request(
            kind="embeddings",
            model=self._embedding_model,
            payload=payload,
        )
        mode = fixture_mode()
        cached = load_fixture("embeddings", fingerprint)
        if cached is not None:
            return cached["embeddings"]

        if mode == "replay":
            raise FileNotFoundError(
                fixture_miss_message("embeddings", fingerprint),
            )

        embeddings = await self._live_client.embed(texts)
        if mode in {"record", "record-missing"}:
            save_fixture("embeddings", fingerprint, {"embeddings": embeddings})
        return embeddings
