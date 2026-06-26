from agentmem.clients.protocols import (
    ChatMessage,
    LLMClient,
)
from agentmem.clients.replay import (
    fingerprint_request,
    fixture_mode,
    load_fixture,
    save_fixture,
)
from pydantic import BaseModel
from typing import TypeVar

T = TypeVar("T", bound=BaseModel)


class ReplayLLMClient:
    """Fingerprint-based LLM client for record/replay tests."""

    def __init__(self, live_client: LLMClient, *, model: str) -> None:
        self._live_client = live_client
        self._model = model

    async def complete_json(
            self,
            messages: list[ChatMessage],
            response_model: type[T],
            *,
            max_tokens: int | None = None,
    ) -> T:
        payload = {
            "messages": [message.model_dump() for message in messages],
            "response_model": response_model.__name__,
            "max_tokens": max_tokens,
        }
        fingerprint = fingerprint_request(
            kind="llm",
            model=self._model,
            payload=payload,
        )
        mode = fixture_mode()
        cached = load_fixture("llm", fingerprint)
        if cached is not None:
            return response_model.model_validate(cached["response"])

        if mode == "replay":
            raise FileNotFoundError(f"Missing LLM replay fixture: llm/{fingerprint}.json")

        result = await self._live_client.complete_json(
            messages,
            response_model,
            max_tokens=max_tokens,
        )
        if mode in {"record", "record-missing"}:
            save_fixture("llm", fingerprint, {"response": result.model_dump(mode="json")})
        return result
