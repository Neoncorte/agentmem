"""Pytest fixtures for agentmem integration and replay tests."""

import os
import pytest
import re
import uuid
from tests.fixture_hygiene import install_replay_access_tracker

install_replay_access_tracker()

from agentmem import create_knowledge_base
from agentmem.clients.replay import fixture_mode
from agentmem.clients.replay_embedder import ReplayEmbedderClient
from agentmem.clients.replay_llm import ReplayLLMClient
from datetime import (
    UTC,
    datetime,
)
from dotenv import load_dotenv
from neo4j import AsyncGraphDatabase
from pathlib import Path
from testcontainers.core.container import DockerContainer
from testcontainers.core.wait_strategies import LogMessageWaitStrategy
from agentmem.devtools.openrouter_env import provider_from_env
from tests.helpers import (
    REPLAY_EMBEDDING_DIMENSIONS,
    REPLAY_EMBEDDING_MODEL,
    REPLAY_EMBEDDING_MODEL_PROVIDER,
    REPLAY_LLM_MODEL,
    REPLAY_LLM_MODEL_PROVIDER,
    REPLAY_SMALL_LLM_MODEL_PROVIDER,
    REFERENCE_TIME,
)

load_dotenv(Path(__file__).resolve().parents[1] / ".env")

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


def pytest_sessionstart(session: pytest.Session) -> None:
    from agentmem.clients.replay import (
        fixture_mode,
        reset_replay_access_log,
    )
    from tests.fixture_hygiene import is_full_suite_run

    if is_full_suite_run(session.config) and fixture_mode() == "replay":
        reset_replay_access_log()


def pytest_sessionfinish(session: pytest.Session, exitstatus: int) -> None:
    from agentmem.clients.replay import (
        read_replay_access_log,
        replay_accessed,
    )
    from tests.fixture_hygiene import (
        is_full_suite_run,
        save_replay_access_manifest,
    )

    accessed = replay_accessed() | read_replay_access_log()
    if not accessed:
        return

    save_replay_access_manifest(
        accessed,
        full_suite=is_full_suite_run(session.config),
        tests_collected=session.testscollected,
        pytest_exitstatus=exitstatus,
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


@pytest.fixture(autouse=True)
def deterministic_uuids_for_integration(request, monkeypatch):
    """Stable entity/document UUIDs so multi-chunk LLM replay fingerprints match fixtures."""
    if request.node.get_closest_marker("integration") is None:
        return

    counter = {"n": 0}

    def _uuid4() -> uuid.UUID:
        counter["n"] += 1
        n = counter["n"]
        return uuid.UUID(f"{n:08x}-0000-4000-8000-{n:012x}")

    monkeypatch.setattr(uuid, "uuid4", _uuid4)


@pytest.fixture
def reference_time() -> datetime:
    return REFERENCE_TIME


@pytest.fixture
def replay_llm():
    from agentmem.clients.openai_llm import OpenAIJsonObjectClient

    model = os.environ.get("OPENAI_MODEL", REPLAY_LLM_MODEL)
    small_llm_model = os.environ.get("OPENAI_SMALL_LLM_MODEL", model)
    live = OpenAIJsonObjectClient(
        api_key=os.environ.get("OPENAI_API_KEY", "test-key"),
        base_url=os.environ.get("OPENAI_BASE_URL"),
        model=model,
        small_llm_model=small_llm_model,
        model_provider=provider_from_env("OPENAI_MODEL_PROVIDER", REPLAY_LLM_MODEL_PROVIDER),
        small_llm_model_provider=provider_from_env(
            "OPENAI_SMALL_LLM_MODEL_PROVIDER",
            REPLAY_SMALL_LLM_MODEL_PROVIDER,
        ),
    )
    return ReplayLLMClient(live, model=model, small_llm_model=small_llm_model)


@pytest.fixture(autouse=True)
def no_entity_extract_hint_for_replay(request, monkeypatch):
    """Replay unit tests: empty hint search keeps LLM carry-over fixtures stable."""
    if request.node.get_closest_marker("replay") is None:
        return
    if request.node.get_closest_marker("entity_extract_hint") is not None:
        return

    async def _no_hint(graph, *, tenant_id, chunk_text, embedder_client):
        del graph, tenant_id, chunk_text, embedder_client
        return []

    monkeypatch.setattr(
        "agentmem.pipeline.extract_entities.search_entity_extract_hint",
        _no_hint,
    )


@pytest.fixture
def replay_embedder():
    from agentmem.clients.openai_embedder import OpenAIEmbedderClient

    live = OpenAIEmbedderClient(
        api_key=os.environ.get("OPENAI_API_KEY", "test-key"),
        base_url=os.environ.get("OPENAI_BASE_URL"),
        embedding_model=os.environ.get("OPENAI_EMBEDDING_MODEL", REPLAY_EMBEDDING_MODEL),
        embedding_model_provider=provider_from_env(
            "OPENAI_EMBEDDING_MODEL_PROVIDER",
            REPLAY_EMBEDDING_MODEL_PROVIDER,
        ),
    )
    return ReplayEmbedderClient(
        live,
        embedding_model=os.environ.get("OPENAI_EMBEDDING_MODEL", REPLAY_EMBEDDING_MODEL),
    )


@pytest.fixture
async def knowledge_base(neo4j_driver, replay_llm, replay_embedder):
    embedding_dimensions = int(
        os.environ.get("AGENTMEM_EMBEDDING_DIMENSIONS", str(REPLAY_EMBEDDING_DIMENSIONS)),
    )
    return await create_knowledge_base(
        driver=neo4j_driver,
        llm_client=replay_llm,
        embedder_client=replay_embedder,
        embedding_dimensions=embedding_dimensions,
    )
