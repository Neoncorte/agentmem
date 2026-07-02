import hashlib
import json
import os
from datetime import (
    UTC,
    datetime,
)
from pathlib import Path
from typing import Any

FIXTURE_MODE_ENV = "AGENTMEM_FIXTURE_MODE"
DEFAULT_FIXTURE_MODE = "replay"

_REPLAY_ACCESS_TRACKING = False
_REPLAY_ACCESSED: set[tuple[str, str]] = set()


def enable_replay_access_tracking() -> None:
    global _REPLAY_ACCESS_TRACKING
    _REPLAY_ACCESS_TRACKING = True


def reset_replay_access_tracking() -> None:
    _REPLAY_ACCESSED.clear()


def replay_accessed() -> set[tuple[str, str]]:
    return set(_REPLAY_ACCESSED)


def replay_access_log_path() -> Path:
    return fixtures_root() / ".replay-access-log.jsonl"


def reset_replay_access_log() -> None:
    replay_access_log_path().unlink(missing_ok=True)


def read_replay_access_log() -> set[tuple[str, str]]:
    log_path = replay_access_log_path()
    if not log_path.exists():
        return set()
    accessed: set[tuple[str, str]] = set()
    for line in log_path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        entry = json.loads(line)
        accessed.add((entry["kind"], entry["fingerprint"]))
    return accessed


def fixture_mode() -> str:
    return os.environ.get(FIXTURE_MODE_ENV, DEFAULT_FIXTURE_MODE).strip().lower()


def fixtures_root() -> Path:
    return Path(__file__).resolve().parents[3] / "tests" / "fixtures"


def fingerprint_request(
        *,
        kind: str,
        model: str,
        payload: dict[str, Any],
) -> str:
    canonical = json.dumps(
        {"kind": kind, "model": model, "payload": payload},
        sort_keys=True,
        ensure_ascii=True,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def fixture_path(kind: str, fingerprint: str) -> Path:
    return fixtures_root() / kind / f"{fingerprint}.json"


def _track_fixture_access(kind: str, fingerprint: str) -> None:
    if not _REPLAY_ACCESS_TRACKING:
        return
    if not fixture_path(kind, fingerprint).exists():
        return
    _REPLAY_ACCESSED.add((kind, fingerprint))
    log_path = replay_access_log_path()
    log_path.parent.mkdir(parents=True, exist_ok=True)
    entry = {
        "kind": kind,
        "fingerprint": fingerprint,
        "recorded_at": datetime.now(tz=UTC).isoformat(),
    }
    with log_path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(entry, sort_keys=True) + "\n")


def load_fixture(kind: str, fingerprint: str) -> dict[str, Any] | None:
    _track_fixture_access(kind, fingerprint)
    path = fixture_path(kind, fingerprint)
    if not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def save_fixture(kind: str, fingerprint: str, data: dict[str, Any]) -> None:
    path = fixture_path(kind, fingerprint)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, sort_keys=True), encoding="utf-8")
    _track_fixture_access(kind, fingerprint)


def fixture_miss_message(kind: str, fingerprint: str) -> str:
    return (
        f"Missing {kind} replay fixture: {kind}/{fingerprint}.json\n"
        "  Local fix: uv run record-fixtures\n"
        "  Targeted: AGENTMEM_FIXTURE_MODE=record-missing uv run pytest path/to/test.py"
    )
