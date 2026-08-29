# Setup

> Local environment: uv, Neo4j, pytest, ruff.

## Summary

Python ≥ 3.12. Package manager is **uv**. Neo4j 5.26+ is the only graph store. Integration tests pull a container via testcontainers; Docker must be available.

## How it works

```bash
uv sync --dev
```

Dependencies are declared in `pyproject.toml`. Do not edit that file by hand for packages — use `uv add` / `uv add --dev`.

### Neo4j for manual runs

```bash
docker compose -f docker-compose.agentmem-test.yml up -d
```

Image `neo4j:5.26.2`. Bolt `bolt://localhost:7687`, auth `neo4j` / `password`. HTTP browser port 7474.

`create_knowledge_base` applies constraints and indexes on first use (`src/agentmem/graph/schema.py`).

### Tests

```bash
uv run pytest -m "not integration"   # unit + replay (no Neo4j)
uv run pytest -m integration         # Neo4j via testcontainers
uv run pytest                        # full suite
uv run ruff check src tests          # lint
uv run ruff format --check src tests # format (CI); omit --check to apply
```

Integration tests do **not** require the compose file; they start their own container. Compose is for running the library against a long-lived DB (see [quickstart](../user/quickstart.md)).

LLM/embedder API keys are needed only for **recording** fixtures, not for default pytest (replay). See [testing](testing.md).

### Direct `KnowledgeBase` construction

If you manage schema yourself:

```python
from agentmem import KnowledgeBase
from agentmem.api.ingest_lock import TenantIngestLock
from agentmem.graph.driver import GraphSessionFactory
from agentmem.graph.schema import apply_schema

graph = GraphSessionFactory(driver, database=None)
async with graph.session() as session:
    await apply_schema(session, embedding_dimensions=1536)

kb = KnowledgeBase(
    graph=graph,
    llm_client=llm_client,
    embedder_client=embedder_client,
    ingest_lock=TenantIngestLock(),
)
```

Prefer `create_knowledge_base` unless you have a reason to share a lock or skip factory wiring.

## Related

- [Quickstart](../user/quickstart.md)
- [Testing](testing.md)
- [Extending](extending.md)
- `docker-compose.agentmem-test.yml`
