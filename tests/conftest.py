"""Pytest fixtures for agentmem integration and replay tests."""

import os
import pytest
import re
import uuid
from agentmem import create_knowledge_base
from agentmem.clients.replay import fixture_mode
from agentmem.clients.replay_embedder import ReplayEmbedderClient
from agentmem.clients.replay_llm import ReplayLLMClient
from neo4j import AsyncGraphDatabase
from testcontainers.core.container import DockerContainer
from testcontainers.core.wait_strategies import LogMessageWaitStrategy

NEO4J_IMAGE = "neo4j:5.26.2"
NEO4J_BOLT_PORT = 7687
NEO4J_AUTH = ("neo4j", "password")


def pytest_configure(config: pytest.Config) -> None:
    if os.environ.get("CI", "").lower() == "true":
        mode = fixture_mode()
        if mode in {"record", "record-missing"}:
            raise RuntimeError(
                f"AGENTMEM_FIXTURE_MODE={mode!r} is not allowed when CI=true"
            )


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
    """Unique tenant per test for integration isolation."""
    return f"tenant-{uuid.uuid4().hex[:12]}-{request.node.name}"


@pytest.fixture
async def knowledge_base(neo4j_driver, replay_llm, replay_embedder):
    return await create_knowledge_base(
        driver=neo4j_driver,
        llm_client=replay_llm,
        embedder_client=replay_embedder,
    )


@pytest.fixture
def replay_llm():
    from agentmem.clients.openai_llm import OpenAIJsonObjectClient

    live = OpenAIJsonObjectClient(
        api_key=os.environ.get("OPENAI_API_KEY", "test-key"),
        base_url=os.environ.get("OPENAI_BASE_URL"),
        model=os.environ.get("OPENAI_MODEL", "gpt-4o-mini"),
    )
    return ReplayLLMClient(live, model=os.environ.get("OPENAI_MODEL", "gpt-4o-mini"))


@pytest.fixture
def replay_embedder():
    from agentmem.clients.openai_embedder import OpenAIEmbedderClient

    live = OpenAIEmbedderClient(
        api_key=os.environ.get("OPENAI_API_KEY", "test-key"),
        base_url=os.environ.get("OPENAI_BASE_URL"),
        embedding_model=os.environ.get("OPENAI_EMBEDDING_MODEL", "text-embedding-3-small"),
    )
    return ReplayEmbedderClient(
        live,
        embedding_model=os.environ.get("OPENAI_EMBEDDING_MODEL", "text-embedding-3-small"),
    )
