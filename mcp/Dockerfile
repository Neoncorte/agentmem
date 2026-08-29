FROM ghcr.io/astral-sh/uv:python3.12-bookworm-slim

WORKDIR /app

# Install agentmem library and MCP server package.
COPY pyproject.toml README.md LICENSE NOTICE /app/
COPY src /app/src
COPY mcp/pyproject.toml mcp/README.md /app/mcp/
COPY mcp/src /app/mcp/src

RUN uv sync --project /app/mcp --no-dev

ENV PATH="/app/mcp/.venv/bin:${PATH}"

WORKDIR /app/mcp

EXPOSE 8000

CMD ["agentmem-mcp", "--transport", "http", "--host", "0.0.0.0", "--port", "8000"]
