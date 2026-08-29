"""Local document fixtures for MCP integration tests."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

DOCUMENTS_DIR = Path(__file__).resolve().parent / "fixtures" / "documents"
DEFAULT_E2E_DOCUMENT = "e2e_corpus.md"
E2E_DOCUMENT_TITLE = "MCP E2E corpus"
E2E_SEARCH_QUERY = "Lignum Inc South Korea"
E2E_REFERENCE_TIME = datetime(2025, 6, 1, 12, 0, 0, tzinfo=UTC)


def load_e2e_document(name: str = DEFAULT_E2E_DOCUMENT) -> str:
    path = DOCUMENTS_DIR / name
    if not path.is_file():
        raise FileNotFoundError(f"MCP e2e document not found: {path}")
    return path.read_text(encoding="utf-8")
