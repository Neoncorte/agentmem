import json
import logging
from typing import (
    Any,
    TypeVar,
)

from openai import AsyncOpenAI
from pydantic import (
    BaseModel,
    ValidationError,
)

from agentmem.clients.llm_json_schema import compact_llm_json_schema
from agentmem.clients.openrouter_retry import call_with_in_flight_retry
from agentmem.clients.protocols import ChatMessage
from agentmem.config import LLM_MAX_RETRIES
from agentmem.models.llm_coerce import normalize_llm_null_sentinels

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
        temperature: float | None = None,
        top_p: float | None = None,
        frequency_penalty: float | None = None,
        presence_penalty: float | None = None,
        seed: int | None = None,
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
        self._top_p = top_p
        self._frequency_penalty = frequency_penalty
        self._presence_penalty = presence_penalty
        self._seed = seed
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
            {"role": message.role, "content": message.content} for message in messages
        ]
        logger.debug(
            "LLM request model=%s messages=%s",
            self._small_llm_model,
            json.dumps(openai_messages, ensure_ascii=False),
        )
        response = await self._create_completion(
            model=self._small_llm_model,
            messages=openai_messages,
            **self._completion_request_kwargs(
                self._small_llm_model_provider,
                max_tokens=max_tokens,
            ),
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
        invalid_content = ""

        for attempt in range(self._max_retries):
            logger.debug(
                "LLM request model=%s attempt=%s/%s messages=%s",
                self._model,
                attempt + 1,
                self._max_retries,
                json.dumps(openai_messages, ensure_ascii=False),
            )
            try:
                response = await self._create_completion(
                    model=self._model,
                    messages=openai_messages,
                    response_format={"type": "json_object"},
                    **self._completion_request_kwargs(
                        self._model_provider,
                        max_tokens=max_tokens,
                    ),
                )
                invalid_content = response.choices[0].message.content or ""
                logger.debug(
                    "LLM response model=%s content=%s",
                    self._model,
                    invalid_content,
                )
                parsed = json.loads(invalid_content)
                parsed = normalize_llm_null_sentinels(parsed)
                return response_model.model_validate(parsed)
            except (ValidationError, json.JSONDecodeError) as exc:
                last_error = exc
                logger.warning(
                    "LLM response failed schema validation (attempt %s/%s)",
                    attempt + 1,
                    self._max_retries,
                )
                if attempt + 1 >= self._max_retries:
                    continue
                openai_messages = self._append_schema_retry_messages(
                    openai_messages,
                    invalid_content=invalid_content,
                    error=exc,
                )
            except Exception:
                raise

        assert last_error is not None
        raise last_error

    async def _create_completion(self, **kwargs: Any) -> Any:
        return await call_with_in_flight_retry(
            lambda: self._client.chat.completions.create(**kwargs),
        )

    def _openrouter_extra_body(self, provider: dict[str, Any] | None) -> dict[str, dict[str, Any]]:
        if provider is None:
            return {}
        return {"extra_body": {"provider": provider}}

    def _completion_request_kwargs(
        self,
        provider: dict[str, Any] | None,
        *,
        max_tokens: int | None = None,
    ) -> dict[str, Any]:
        kwargs: dict[str, Any] = {}
        if self._temperature is not None:
            kwargs["temperature"] = self._temperature
        if max_tokens is not None:
            kwargs["max_tokens"] = max_tokens
        if self._top_p is not None:
            kwargs["top_p"] = self._top_p
        if self._frequency_penalty is not None:
            kwargs["frequency_penalty"] = self._frequency_penalty
        if self._presence_penalty is not None:
            kwargs["presence_penalty"] = self._presence_penalty
        if self._seed is not None:
            kwargs["seed"] = self._seed
        kwargs.update(self._openrouter_extra_body(provider))
        return kwargs

    def _schema_instruction_suffix(self, response_model: type[BaseModel]) -> str:
        schema = compact_llm_json_schema(response_model)
        return (
            "\n\nRespond with a valid JSON object that strictly follows "
            f"this schema:\n{json.dumps(schema, indent=2)}"
        )

    def _validation_error_text(self, error: Exception) -> str:
        if isinstance(error, ValidationError):
            lines: list[str] = []
            for item in error.errors():
                location = ".".join(str(part) for part in item.get("loc", ()))
                message = item.get("msg", "")
                if location:
                    lines.append(f"- {location}: {message}")
                else:
                    lines.append(f"- {message}")
            return "\n".join(lines) if lines else str(error)
        return str(error)

    def _append_schema_retry_messages(
        self,
        openai_messages: list[dict[str, str]],
        *,
        invalid_content: str,
        error: Exception,
    ) -> list[dict[str, str]]:
        messages = list(openai_messages)
        if invalid_content.strip():
            messages.append({"role": "assistant", "content": invalid_content})

        error_kind = (
            "valid JSON matching the required schema"
            if isinstance(error, ValidationError)
            else "valid JSON"
        )
        messages.append(
            {
                "role": "user",
                "content": (
                    f"Your previous response was not {error_kind}.\n\n"
                    f"Validation errors:\n{self._validation_error_text(error)}\n\n"
                    "Regenerate a corrected JSON object that strictly follows the schema. "
                    "Return ONLY the JSON object."
                ),
            },
        )
        return messages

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
