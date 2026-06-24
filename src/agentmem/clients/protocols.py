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
    async def complete_json[T: BaseModel](
            self,
            messages: list[ChatMessage],
            response_model: type[T],
            *,
            max_tokens: int | None = None,
    ) -> T: ...


class EmbedderClient(Protocol):
    async def embed(self, texts: list[str]) -> list[list[float]]: ...
