import hashlib
import json
import os
from pathlib import Path
from typing import Any

FIXTURE_MODE_ENV = "AGENTMEM_FIXTURE_MODE"
DEFAULT_FIXTURE_MODE = "replay"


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


def load_fixture(kind: str, fingerprint: str) -> dict[str, Any] | None:
    path = fixture_path(kind, fingerprint)
    if not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def save_fixture(kind: str, fingerprint: str, data: dict[str, Any]) -> None:
    path = fixture_path(kind, fingerprint)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, sort_keys=True), encoding="utf-8")
