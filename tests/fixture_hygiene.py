"""Helpers for detecting orphaned files under tests/fixtures/."""

from __future__ import annotations

import json
import re
import shutil
from agentmem.clients.replay import (
    read_replay_access_log,
    replay_accessed,
)
from datetime import (
    UTC,
    datetime,
)
from pathlib import Path
from typing import Any

TESTS_ROOT = Path(__file__).resolve().parent
FIXTURES_ROOT = TESTS_ROOT / "fixtures"
DOCUMENTS_DIR = FIXTURES_ROOT / "documents"
EXPECTED_DIR = FIXTURES_ROOT / "expected"
REPLAY_ACCESS_MANIFEST = FIXTURES_ROOT / ".replay-access-manifest.json"
PRUNE_TRASH_ROOT = FIXTURES_ROOT / ".prune-trash"


def install_replay_access_tracker() -> None:
    """Enable fixture access tracking for hygiene (called from conftest)."""
    from agentmem.clients.replay import enable_replay_access_tracking

    enable_replay_access_tracking()


def replay_accessed_fixtures() -> set[tuple[str, str]]:
    return replay_accessed() | read_replay_access_log()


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


def save_replay_access_manifest(
        accessed: set[tuple[str, str]],
        *,
        full_suite: bool,
        tests_collected: int,
        pytest_exitstatus: int,
) -> None:
    log_accessed = read_replay_access_log()
    merged = accessed | log_accessed
    payload = {
        "full_suite": full_suite,
        "pytest_passed": pytest_exitstatus == 0,
        "pytest_exitstatus": pytest_exitstatus,
        "tests_collected": tests_collected,
        "generated_at": datetime.now(tz=UTC).isoformat(),
        "accessed": sorted([kind, fingerprint] for kind, fingerprint in merged),
        "accessed_in_memory": len(accessed),
        "accessed_in_log": len(log_accessed),
    }
    REPLAY_ACCESS_MANIFEST.write_text(
        json.dumps(payload, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def load_replay_access_manifest() -> dict[str, Any] | None:
    if not REPLAY_ACCESS_MANIFEST.exists():
        return None
    return json.loads(REPLAY_ACCESS_MANIFEST.read_text(encoding="utf-8"))


def accessed_from_manifest(manifest: dict[str, Any]) -> set[tuple[str, str]]:
    accessed: set[tuple[str, str]] = set()
    for kind, fingerprint in manifest.get("accessed", []):
        accessed.add((kind, fingerprint))
    return accessed


def manifest_is_prune_ready(manifest: dict[str, Any]) -> tuple[bool, str]:
    if not manifest.get("full_suite"):
        return False, "manifest was not produced by a full-suite `uv run pytest` run"
    if not manifest.get("pytest_passed"):
        return False, "manifest was written after a failing pytest run"
    if not manifest.get("accessed"):
        return False, "manifest contains no accessed replay fixtures"
    return True, ""


def delete_paths(paths: list[Path]) -> None:
    for path in paths:
        path.unlink(missing_ok=True)


def new_prune_trash_session() -> Path:
    timestamp = datetime.now(tz=UTC).strftime("%Y%m%dT%H%M%SZ")
    session = PRUNE_TRASH_ROOT / timestamp
    session.mkdir(parents=True, exist_ok=False)
    return session


def move_paths_to_trash(paths: list[Path], *, session: Path | None = None) -> Path:
    """Move replay JSON out of the tree instead of deleting (recoverable)."""
    if not paths:
        raise ValueError("move_paths_to_trash requires at least one path")
    trash_session = session or new_prune_trash_session()
    for path in paths:
        relative = path.relative_to(FIXTURES_ROOT)
        destination = trash_session / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(path), str(destination))
    manifest = {
        "moved_at": datetime.now(tz=UTC).isoformat(),
        "count": len(paths),
        "files": sorted(str(path.relative_to(FIXTURES_ROOT)) for path in paths),
    }
    (trash_session / "manifest.json").write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return trash_session


def list_prune_trash_sessions() -> list[Path]:
    if not PRUNE_TRASH_ROOT.is_dir():
        return []
    return sorted(
        (path for path in PRUNE_TRASH_ROOT.iterdir() if path.is_dir()),
        reverse=True,
    )


def restore_prune_trash_session(
        session: Path,
        *,
        overwrite: bool = False,
) -> tuple[int, int]:
    """Move files from a trash session back into tests/fixtures/."""
    restored = 0
    skipped = 0
    for path in sorted(session.rglob("*.json")):
        if path.name == "manifest.json" and path.parent == session:
            continue
        relative = path.relative_to(session)
        if relative.parts[0] not in {"llm", "embeddings"}:
            continue
        destination = FIXTURES_ROOT / relative
        if destination.exists() and not overwrite:
            skipped += 1
            continue
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(path), str(destination))
        restored += 1
    return restored, skipped
