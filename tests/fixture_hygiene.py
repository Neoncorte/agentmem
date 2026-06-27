"""Helpers for detecting orphaned files under tests/fixtures/."""

from __future__ import annotations

import re
import sys
from pathlib import Path

TESTS_ROOT = Path(__file__).resolve().parent
FIXTURES_ROOT = TESTS_ROOT / "fixtures"
DOCUMENTS_DIR = FIXTURES_ROOT / "documents"
EXPECTED_DIR = FIXTURES_ROOT / "expected"

REPLAY_ACCESSED: set[tuple[str, str]] = set()
_TRACKER_INSTALLED = False


def install_replay_access_tracker() -> None:
    """Wrap load_fixture so replay JSON usage is visible to test_fixture_hygiene."""
    global _TRACKER_INSTALLED
    if _TRACKER_INSTALLED:
        return

    import agentmem.clients.replay as replay_mod

    original_load = replay_mod.load_fixture

    def tracking_load(kind: str, fingerprint: str):
        path = replay_mod.fixture_path(kind, fingerprint)
        if path.exists():
            REPLAY_ACCESSED.add((kind, fingerprint))
        return original_load(kind, fingerprint)

    replay_mod.load_fixture = tracking_load
    for module in list(sys.modules.values()):
        if module is None:
            continue
        if getattr(module, "load_fixture", None) is original_load:
            module.load_fixture = tracking_load

    _TRACKER_INSTALLED = True


def _referenced_from_tests(pattern: re.Pattern[str]) -> set[str]:
    referenced: set[str] = set()
    for path in TESTS_ROOT.rglob("*.py"):
        if path.name in {"fixture_hygiene.py", "check_unused_fixtures.py"}:
            continue
        for match in pattern.finditer(path.read_text(encoding="utf-8")):
            referenced.add(match.group(1))
    return referenced


def referenced_document_fixtures() -> set[str]:
    return _referenced_from_tests(re.compile(r"""load_document\(\s*["']([^"']+)["']\s*\)"""))


def referenced_expected_fixtures() -> set[str]:
    return _referenced_from_tests(re.compile(r"""load_expected\(\s*["']([^"']+)["']\s*\)"""))


def _on_disk_json(kind: str) -> set[str]:
    directory = FIXTURES_ROOT / kind
    if not directory.is_dir():
        return set()
    return {path.stem for path in directory.glob("*.json")}


def unused_document_fixtures() -> list[Path]:
    referenced = referenced_document_fixtures()
    return sorted(
        path
        for path in DOCUMENTS_DIR.glob("*")
        if path.is_file() and path.name not in referenced
    )


def unused_expected_fixtures() -> list[Path]:
    referenced = referenced_expected_fixtures()
    return sorted(
        path
        for path in EXPECTED_DIR.glob("*")
        if path.is_file() and path.name not in referenced
    )


def unused_replay_fixtures(accessed: set[tuple[str, str]]) -> list[Path]:
    accessed_by_kind = {"llm": set(), "embeddings": set()}
    for kind, fingerprint in accessed:
        accessed_by_kind[kind].add(fingerprint)

    unused: list[Path] = []
    for kind in ("llm", "embeddings"):
        for fingerprint in sorted(_on_disk_json(kind) - accessed_by_kind[kind]):
            unused.append(FIXTURES_ROOT / kind / f"{fingerprint}.json")
    return unused


def format_unused(paths: list[Path]) -> str:
    return "\n".join(f"  {path.relative_to(TESTS_ROOT.parent)}" for path in paths)


def is_full_suite_run(config) -> bool:
    """Replay orphan detection needs every test in one pytest invocation."""
    markexpr = (getattr(config.option, "markexpr", "") or "").strip()
    if markexpr:
        return False

    file_or_dir = getattr(config.option, "file_or_dir", None) or []
    if not file_or_dir:
        return True

    tests_root = TESTS_ROOT.resolve()
    selected = {Path(path).resolve() for path in file_or_dir}
    return selected == {tests_root}
