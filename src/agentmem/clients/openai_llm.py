import json
import logging
from agentmem.clients.protocols import ChatMessage
from agentmem.config import LLM_MAX_RETRIES
from openai import AsyncOpenAI
from pydantic import (
    BaseModel,
    ValidationError,
)
from typing import (
    Any,
    TypeVar,
)

logger = logging.getLogger(__name__)

T = TypeVar("T", bound=BaseModel)


class OpenAIJsonObjectClient:
    """OpenAI-compatible client using json_object response format."""

    def __init__(
            self,
            *,
            api_key: str,
            base_url: str | None = None,
            model: str,
            small_llm_model: str,
            temperature: float = 0.01,
            max_retries: int = LLM_MAX_RETRIES,
            model_provider: dict[str, Any] | None = None,
            small_llm_model_provider: dict[str, Any] | None = None,
    ) -> None:
        if not small_llm_model.strip():
            raise ValueError("small_llm_model must be a non-empty model identifier")
        self._client = AsyncOpenAI(api_key=api_key, base_url=base_url)
        self._model = model
        self._small_llm_model = small_llm_model
        self._temperature = temperature
        self._max_retries = max_retries
        self._model_provider = model_provider
        self._small_llm_model_provider = small_llm_model_provider

    @property
    def model(self) -> str:
        return self._model

    @property
    def small_llm_model(self) -> str:
        return self._small_llm_model

    async def complete_text(
            self,
            messages: list[ChatMessage],
            *,
            max_tokens: int | None = None,
    ) -> str:
        openai_messages = [
            {"role": message.role, "content": message.content}
            for message in messages
        ]
        logger.debug(
            "LLM request model=%s messages=%s",
            self._small_llm_model,
            json.dumps(openai_messages, ensure_ascii=False),
        )
        response = await self._client.chat.completions.create(
            model=self._small_llm_model,
            messages=openai_messages,
            temperature=self._temperature,
            max_tokens=max_tokens,
            **self._openrouter_extra_body(self._small_llm_model_provider),
        )
        content = (response.choices[0].message.content or "").strip()
        logger.debug("LLM response model=%s content=%s", self._small_llm_model, content)
        return content

    async def complete_json(
            self,
            messages: list[ChatMessage],
            response_model: type[T],
            *,
            max_tokens: int | None = None,
    ) -> T:
        schema_suffix = self._schema_instruction_suffix(response_model)
        openai_messages = self._build_openai_messages(messages, schema_suffix)
        last_error: Exception | None = None

        logger.debug(
            "LLM request model=%s messages=%s",
            self._model,
            json.dumps(openai_messages, ensure_ascii=False),
        )
        for attempt in range(self._max_retries):
            try:
                response = await self._client.chat.completions.create(
                    model=self._model,
                    messages=openai_messages,
                    temperature=self._temperature,
                    max_tokens=max_tokens,
                    response_format={"type": "json_object"},
                    **self._openrouter_extra_body(self._model_provider),
                )
                content = response.choices[0].message.content or ""
                logger.debug("LLM response model=%s content=%s", self._model, content)
                parsed = json.loads(content)
                return response_model.model_validate(parsed)
            except (ValidationError, json.JSONDecodeError) as exc:
                last_error = exc
                logger.warning(
                    "LLM response failed schema validation (attempt %s/%s)",
                    attempt + 1,
                    self._max_retries,
                )
            except Exception:
                raise

        assert last_error is not None
        raise last_error

    def _openrouter_extra_body(self, provider: dict[str, Any] | None) -> dict[str, dict[str, Any]]:
        if provider is None:
            return {}
        return {"extra_body": {"provider": provider}}

    def _schema_instruction_suffix(self, response_model: type[BaseModel]) -> str:
        schema = response_model.model_json_schema()
        return (
            "\n\nRespond with a valid JSON object that strictly follows "
            f"this schema:\n{json.dumps(schema, indent=2)}"
        )

    def _build_openai_messages(
            self,
            messages: list[ChatMessage],
            schema_suffix: str,
    ) -> list[dict[str, str]]:
        openai_messages: list[dict[str, str]] = []
        system_patched = False

        for message in messages:
            content = message.content
            if message.role == "system" and not system_patched:
                content += schema_suffix
                system_patched = True
            openai_messages.append({"role": message.role, "content": content})

        if not system_patched:
            openai_messages.insert(0, {"role": "system", "content": schema_suffix.strip()})
        return openai_messages
