from agentmem.config import (
    CHUNK_SPLIT_PROMPT_VERSION,
    MAX_CHUNK_TOKENS,
)

SPLIT_PROMPT_TEMPLATE = (
    "You are a text splitter. Split the following document into self-contained "
    "sections of at most {max_tokens} tokens each.\n"
    "Separate sections with a line containing only '---'.\n"
    "Do not add any explanation — only output the sections.\n\n"
    "{text}"
)


def build_split_prompt(text: str) -> str:
    return SPLIT_PROMPT_TEMPLATE.format(max_tokens=MAX_CHUNK_TOKENS, text=text)


def split_prompt_version() -> str:
    return CHUNK_SPLIT_PROMPT_VERSION
