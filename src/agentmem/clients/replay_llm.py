from agentmem.clients.protocols import (
    ChatMessage,
    LLMClient,
)
from agentmem.clients.replay import (
    fingerprint_request,
    fixture_miss_message,
    fixture_mode,
    load_fixture,
    save_fixture,
)
from agentmem.models.llm_coerce import normalize_llm_null_sentinels
from agentmem.pipeline.prompts.chunk_split import split_prompt_version
from pydantic import BaseModel
from typing import TypeVar

T = TypeVar("T", bound=BaseModel)


class ReplayLLMClient:
    """Fingerprint-based LLM client for record/replay tests."""

    def __init__(
            self,
            live_client: LLMClient,
            *,
            model: str,
            small_llm_model: str,
    ) -> None:
        self._live_client = live_client
        self._model = model
        self._small_llm_model = small_llm_model

    @property
    def model(self) -> str:
        return self._model

    @property
    def small_llm_model(self) -> str:
        return self._small_llm_model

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
            return response_model.model_validate(
                normalize_llm_null_sentinels(cached["response"]),
            )

        if mode == "replay":
            raise FileNotFoundError(fixture_miss_message("llm", fingerprint))

        result = await self._live_client.complete_json(
            messages,
            response_model,
            max_tokens=max_tokens,
        )
        if mode in {"record", "record-missing"}:
            save_fixture("llm", fingerprint, {"response": result.model_dump(mode="json")})
        return result

    async def complete_text(
            self,
            messages: list[ChatMessage],
            *,
            max_tokens: int | None = None,
    ) -> str:
        payload = {
            "messages": [message.model_dump() for message in messages],
            "max_tokens": max_tokens,
            "response_kind": "text",
            "prompt_version": split_prompt_version(),
        }
        fingerprint = fingerprint_request(
            kind="llm",
            model=self._small_llm_model,
            payload=payload,
        )
        mode = fixture_mode()
        cached = load_fixture("llm", fingerprint)
        if cached is not None:
            return str(cached["response"])

        if mode == "replay":
            raise FileNotFoundError(fixture_miss_message("llm", fingerprint))

        result = await self._live_client.complete_text(
            messages,
            max_tokens=max_tokens,
        )
        if mode in {"record", "record-missing"}:
            save_fixture("llm", fingerprint, {"response": result})
        return result
