from pydantic import BaseModel
from typing import (
    Literal,
    Protocol,
    TypeVar,
)

T = TypeVar("T", bound=BaseModel)


class ChatMessage(BaseModel):
    role: Literal["system", "user", "assistant"]
    content: str


class LLMClient(Protocol):
    @property
    def model(self) -> str: ...

    @property
    def small_llm_model(self) -> str:
        """Non-empty model id for chunker LLM text splitter (not extraction)."""
        ...

    async def complete_json[T: BaseModel](
            self,
            messages: list[ChatMessage],
            response_model: type[T],
            *,
            max_tokens: int | None = None,
    ) -> T: ...

    async def complete_text(
            self,
            messages: list[ChatMessage],
            *,
            max_tokens: int | None = None,
    ) -> str: ...


class EmbedderClient(Protocol):
    async def embed(self, texts: list[str]) -> list[list[float]]: ...
