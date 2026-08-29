import json

import pytest
from tests.fixture_hygiene import (
    REPLAY_ACCESS_MANIFEST,
    accessed_from_manifest,
    manifest_is_prune_ready,
    move_paths_to_trash,
    restore_prune_trash_session,
    save_replay_access_manifest,
    unused_replay_fixtures,
)
from tests.testutils.replay import (
    enable_replay_access_tracking,
    read_replay_access_log,
    reset_replay_access_tracking,
)


@pytest.fixture(autouse=True)
def _clean_tracker():
    reset_replay_access_tracking()
    yield
    reset_replay_access_tracking()


def test_save_and_load_manifest_roundtrip(monkeypatch, tmp_path):
    manifest_path = tmp_path / "manifest.json"
    monkeypatch.setattr("tests.fixture_hygiene.REPLAY_ACCESS_MANIFEST", manifest_path)
    monkeypatch.setattr("tests.fixture_hygiene.read_replay_access_log", lambda: set())

    accessed = {("llm", "abc123"), ("embeddings", "def456")}
    save_replay_access_manifest(
        accessed,
        full_suite=True,
        tests_collected=42,
        pytest_exitstatus=0,
    )

    payload = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert payload["full_suite"] is True
    assert payload["pytest_passed"] is True
    assert payload["pytest_exitstatus"] == 0
    assert payload["tests_collected"] == 42
    assert payload["accessed"] == [["embeddings", "def456"], ["llm", "abc123"]]
    assert accessed_from_manifest(payload) == accessed


def test_manifest_is_prune_ready_requires_green_full_suite():
    ready, _ = manifest_is_prune_ready(
        {
            "full_suite": False,
            "pytest_passed": True,
            "accessed": [["llm", "x"]],
        }
    )
    assert ready is False

    ready, _ = manifest_is_prune_ready(
        {
            "full_suite": True,
            "pytest_passed": False,
            "accessed": [["llm", "x"]],
        }
    )
    assert ready is False

    ready, reason = manifest_is_prune_ready(
        {
            "full_suite": True,
            "pytest_passed": True,
            "accessed": [["llm", "x"]],
        }
    )
    assert ready is True
    assert reason == ""


def test_unused_replay_fixtures_excludes_accessed(tmp_path, monkeypatch):
    llm_dir = tmp_path / "llm"
    llm_dir.mkdir()
    (llm_dir / "keep.json").write_text("{}", encoding="utf-8")
    (llm_dir / "drop.json").write_text("{}", encoding="utf-8")

    monkeypatch.setattr("tests.fixture_hygiene.FIXTURES_ROOT", tmp_path)

    unused = unused_replay_fixtures({("llm", "keep")})
    assert [path.name for path in unused] == ["drop.json"]


def test_load_fixture_tracks_access_with_direct_import(monkeypatch, tmp_path):
    llm_dir = tmp_path / "llm"
    llm_dir.mkdir()
    (llm_dir / "abc123.json").write_text('{"ok": true}', encoding="utf-8")

    monkeypatch.setattr("tests.testutils.replay.fixtures_root", lambda: tmp_path)
    enable_replay_access_tracking()

    from tests.testutils.replay import load_fixture as direct_load_fixture

    direct_load_fixture("llm", "abc123")
    from tests.testutils import replay as replay_mod

    assert ("llm", "abc123") in replay_mod.replay_accessed()


def test_move_paths_to_trash_and_restore(tmp_path, monkeypatch):
    fixtures_root = tmp_path / "fixtures"
    llm_dir = fixtures_root / "llm"
    llm_dir.mkdir(parents=True)
    orphan = llm_dir / "orphan.json"
    orphan.write_text("{}", encoding="utf-8")
    keep = llm_dir / "keep.json"
    keep.write_text("{}", encoding="utf-8")

    trash_root = fixtures_root / ".prune-trash"
    monkeypatch.setattr("tests.fixture_hygiene.FIXTURES_ROOT", fixtures_root)
    monkeypatch.setattr("tests.fixture_hygiene.PRUNE_TRASH_ROOT", trash_root)

    session = move_paths_to_trash([orphan])
    assert not orphan.exists()
    assert (session / "llm" / "orphan.json").exists()

    restored, skipped = restore_prune_trash_session(session)
    assert restored == 1
    assert skipped == 0
    assert orphan.exists()


def test_read_replay_access_log_dedupes(monkeypatch, tmp_path):
    log_path = tmp_path / ".replay-access-log.jsonl"
    log_path.write_text(
        '{"kind":"llm","fingerprint":"abc"}\n{"kind":"llm","fingerprint":"abc"}\n',
        encoding="utf-8",
    )
    monkeypatch.setattr("tests.testutils.replay.replay_access_log_path", lambda: log_path)

    assert read_replay_access_log() == {("llm", "abc")}


def test_replay_access_manifest_path_is_under_fixtures():
    assert REPLAY_ACCESS_MANIFEST.name == ".replay-access-manifest.json"
    assert REPLAY_ACCESS_MANIFEST.parent.name == "fixtures"
