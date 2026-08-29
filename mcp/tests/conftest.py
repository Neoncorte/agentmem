"""Pytest fixtures for MCP integration tests."""

from __future__ import annotations

import os
import re
import secrets
import socket
import subprocess
import sys
import time
import uuid
from pathlib import Path

import pytest
from neo4j import AsyncGraphDatabase
from testcontainers.core.container import DockerContainer
from testcontainers.core.wait_strategies import LogMessageWaitStrategy
from tests.testutils.replay_embedder import ReplayEmbedderClient
from tests.testutils.replay_llm import ReplayLLMClient

from agentmem.models.enums import ContentType, SourceType
from mcp_e2e_support import (
    E2E_DOCUMENT_TITLE,
    E2E_REFERENCE_TIME,
    E2E_SEARCH_QUERY,
    load_e2e_document,
)

MCP_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = MCP_ROOT.parent
NEO4J_IMAGE = "neo4j:5.26.2"
NEO4J_BOLT_PORT = 7687
NEO4J_AUTH = ("neo4j", "password")


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


@pytest.fixture(scope="session")
def neo4j_container():
    container = (
        DockerContainer(NEO4J_IMAGE)
        .with_exposed_ports(NEO4J_BOLT_PORT)
        .with_env("NEO4J_AUTH", f"{NEO4J_AUTH[0]}/{NEO4J_AUTH[1]}")
        .waiting_for(LogMessageWaitStrategy(re.compile(r"Remote interface available at")))
    )
    with container:
        yield container


def _neo4j_bolt_uri(container: DockerContainer) -> str:
    host = container.get_container_host_ip()
    port = container.get_exposed_port(NEO4J_BOLT_PORT)
    return f"bolt://{host}:{port}"


@pytest.fixture(scope="session")
async def neo4j_driver(neo4j_container):
    driver = AsyncGraphDatabase.driver(_neo4j_bolt_uri(neo4j_container), auth=NEO4J_AUTH)
    await driver.verify_connectivity()
    try:
        yield driver
    finally:
        await driver.close()


@pytest.fixture
def tenant_id(request) -> str:
    return f"mcp-e2e-{secrets.token_hex(6)}-{request.node.name}"


@pytest.fixture(autouse=True)
def deterministic_uuids_for_integration(request, monkeypatch):
    if request.node.get_closest_marker("integration") is None:
        return

    counter = {"n": 0}

    def _uuid4() -> uuid.UUID:
        counter["n"] += 1
        n = counter["n"]
        return uuid.UUID(f"{n:08x}-0000-4000-8000-{n:012x}")

    monkeypatch.setattr(uuid, "uuid4", _uuid4)


@pytest.fixture
def replay_llm():
    from tests.helpers import (
        REPLAY_LLM_MODEL,
        REPLAY_LLM_MODEL_PROVIDER,
        REPLAY_SMALL_LLM_MODEL_PROVIDER,
    )

    from agentmem.clients.openai_llm import OpenAIJsonObjectClient

    live = OpenAIJsonObjectClient(
        api_key=os.environ.get("OPENAI_API_KEY", "test-key"),
        base_url=os.environ.get("OPENAI_BASE_URL"),
        model=REPLAY_LLM_MODEL,
        small_llm_model=REPLAY_LLM_MODEL,
        model_provider=REPLAY_LLM_MODEL_PROVIDER,
        small_llm_model_provider=REPLAY_SMALL_LLM_MODEL_PROVIDER,
    )
    return ReplayLLMClient(live, model=REPLAY_LLM_MODEL, small_llm_model=REPLAY_LLM_MODEL)


@pytest.fixture
def replay_embedder():
    from tests.helpers import (
        REPLAY_EMBEDDING_DIMENSIONS,
        REPLAY_EMBEDDING_MODEL,
        REPLAY_EMBEDDING_MODEL_PROVIDER,
    )

    from agentmem.clients.openai_embedder import OpenAIEmbedderClient

    live = OpenAIEmbedderClient(
        api_key=os.environ.get("OPENAI_API_KEY", "test-key"),
        base_url=os.environ.get("OPENAI_BASE_URL"),
        embedding_model=REPLAY_EMBEDDING_MODEL,
        embedding_dimensions=REPLAY_EMBEDDING_DIMENSIONS,
        embedding_model_provider=REPLAY_EMBEDDING_MODEL_PROVIDER,
    )
    return ReplayEmbedderClient(live, embedding_model=REPLAY_EMBEDDING_MODEL)


@pytest.fixture
async def knowledge_base(neo4j_driver, replay_llm, replay_embedder):
    from tests.helpers import REPLAY_EMBEDDING_DIMENSIONS

    from agentmem import create_knowledge_base

    return await create_knowledge_base(
        driver=neo4j_driver,
        llm_client=replay_llm,
        embedder_client=replay_embedder,
        embedding_dimensions=REPLAY_EMBEDDING_DIMENSIONS,
    )


@pytest.fixture
async def graph_store(neo4j_driver):
    from agentmem.api.graph_store import GraphStore
    from agentmem.graph.driver import GraphSessionFactory

    return GraphStore(GraphSessionFactory(neo4j_driver))


@pytest.fixture
async def seeded_kb_ids(knowledge_base, graph_store, tenant_id):
    """Ingest the local MCP e2e markdown corpus before MCP tool calls."""
    report = await knowledge_base.add_document(
        load_e2e_document(),
        tenant_id=tenant_id,
        content_type=ContentType.MARKDOWN,
        source_type=SourceType.FILE,
        title=E2E_DOCUMENT_TITLE,
        reference_time=E2E_REFERENCE_TIME,
    )

    chunks = await graph_store.list_chunks_for_document(tenant_id, report.document_uuid)
    if not chunks:
        raise RuntimeError("add_document did not create chunks for MCP e2e")

    chunk_uuid = chunks[0].uuid

    async with graph_store._graph.session() as session:
        entity_rows = await (
            await session.run(
                """
            MATCH (e:Entity {tenant_id: $tenant_id})
            RETURN e.uuid AS uuid, e.canonical_name AS canonical_name
            ORDER BY e.canonical_name
            """,
                tenant_id=tenant_id,
            )
        ).data()
        fact_rows = await (
            await session.run(
                """
            MATCH ()-[r:RELATES_TO {tenant_id: $tenant_id}]->()
            RETURN r.uuid AS uuid, r.fact AS fact
            ORDER BY r.fact
            """,
                tenant_id=tenant_id,
            )
        ).data()

    if not entity_rows or not fact_rows:
        raise RuntimeError("add_document did not create entities/facts for MCP e2e")

    entity_uuid = next(row["uuid"] for row in entity_rows if row["canonical_name"] == "Lignum Inc.")

    return {
        "document_uuid": report.document_uuid,
        "chunk_uuid": chunk_uuid,
        "entity_uuid": entity_uuid,
        "fact_uuid": fact_rows[0]["uuid"],
        "search_query": E2E_SEARCH_QUERY,
    }


def _wait_for_http(port: int, *, timeout_s: float = 30.0) -> None:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=1.0):
                return
        except OSError:
            time.sleep(0.2)
    raise TimeoutError(f"MCP server did not start on port {port}")


def _start_mcp_server(
    neo4j_container: DockerContainer,
    *,
    env_overrides: dict[str, str] | None = None,
) -> tuple[str, subprocess.Popen[str], int]:
    from tests.helpers import REPLAY_EMBEDDING_DIMENSIONS

    port = _free_port()
    env = os.environ.copy()
    env.update(
        {
            "PYTHONPATH": f"{MCP_ROOT / 'src'}{os.pathsep}{REPO_ROOT}",
            "OPENAI_API_KEY": os.environ.get("OPENAI_API_KEY", "test-key"),
            "NEO4J_URI": _neo4j_bolt_uri(neo4j_container),
            "NEO4J_USER": NEO4J_AUTH[0],
            "NEO4J_PASSWORD": NEO4J_AUTH[1],
            "AGENTMEM_TENANT_ID": "unused-default",
            "AGENTMEM_EMBEDDING_DIMENSIONS": str(REPLAY_EMBEDDING_DIMENSIONS),
            "AGENTMEM_MCP_HOST": "127.0.0.1",
            "AGENTMEM_MCP_PORT": str(port),
            "AGENTMEM_MCP_ENABLE_INGEST": "false",
            "AGENTMEM_MCP_LOCK_TENANT": "false",
            "AGENTMEM_FIXTURE_MODE": "replay",
        }
    )
    if env_overrides:
        env.update(env_overrides)
    proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "agentmem_mcp.server",
            "--transport",
            "http",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
        ],
        cwd=MCP_ROOT,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    _wait_for_http(port)
    return f"http://127.0.0.1:{port}/mcp", proc, port


@pytest.fixture
def mcp_server_process(neo4j_container):
    proc: subprocess.Popen[str] | None = None
    try:
        url, proc, _port = _start_mcp_server(neo4j_container)
        yield url, proc
    finally:
        if proc is not None:
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=5)


@pytest.fixture
def mcp_server_locked_to_tenant(neo4j_container, tenant_id):
    proc: subprocess.Popen[str] | None = None
    try:
        url, proc, _port = _start_mcp_server(
            neo4j_container,
            env_overrides={
                "AGENTMEM_TENANT_ID": tenant_id,
                "AGENTMEM_MCP_LOCK_TENANT": "true",
            },
        )
        yield url, proc
    finally:
        if proc is not None:
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=5)
