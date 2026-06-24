from agentmem.clients.protocols import EmbedderClient
from agentmem.clients.replay import (
    fingerprint_request,
    fixture_mode,
    load_fixture,
    save_fixture,
)


class ReplayEmbedderClient:
    """Fingerprint-based embedder client for record/replay tests."""

    def __init__(self, live_client: EmbedderClient, *, embedding_model: str) -> None:
        self._live_client = live_client
        self._embedding_model = embedding_model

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
                f"Missing embeddings replay fixture: embeddings/{fingerprint}.json"
            )

        embeddings = await self._live_client.embed(texts)
        if mode in {"record", "record-missing"}:
            save_fixture("embeddings", fingerprint, {"embeddings": embeddings})
        return embeddings
