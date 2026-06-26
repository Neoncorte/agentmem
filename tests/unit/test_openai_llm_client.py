import pytest

from agentmem.clients.openai_llm import OpenAIJsonObjectClient


def test_openai_client_rejects_empty_small_llm_model():
    with pytest.raises(ValueError, match="small_llm_model must be a non-empty"):
        OpenAIJsonObjectClient(
            api_key="test-key",
            model="gpt-4o",
            small_llm_model="   ",
        )
