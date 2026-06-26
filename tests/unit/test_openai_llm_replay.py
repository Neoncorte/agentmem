import pytest
from agentmem.clients.protocols import ChatMessage
from pydantic import BaseModel


class HelloResponse(BaseModel):
    answer: str


@pytest.mark.replay
async def test_replay_llm_returns_structured_response(replay_llm):
    messages = [ChatMessage(role="user", content="Say hello in one word.")]
    result = await replay_llm.complete_json(messages, HelloResponse)
    assert result.answer.lower() == "hello"
