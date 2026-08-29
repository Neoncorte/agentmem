"""CLI for LLM/embedding replay fixture workflows."""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from tests.fixture_hygiene import (  # noqa: E402
    PRUNE_TRASH_ROOT,
    REPLAY_ACCESS_MANIFEST,
    accessed_from_manifest,
    format_unused,
    list_prune_trash_sessions,
    load_replay_access_manifest,
    manifest_is_prune_ready,
    move_paths_to_trash,
    restore_prune_trash_session,
    unused_replay_fixtures,
)

RECORD_MISSING = "record-missing"
REPLAY = "replay"


def _ensure_not_ci() -> None:
    if os.environ.get("CI", "").lower() == "true":
        raise SystemExit("record-fixtures must not run when CI=true")


def _run_pytest(args: Sequence[str], *, env: dict[str, str] | None = None) -> int:
    command = ["uv", "run", "pytest", *args]
    merged_env = os.environ.copy()
    if env:
        merged_env.update(env)
    print(f"+ {' '.join(command)}")
    return subprocess.run(command, cwd=PROJECT_ROOT, env=merged_env, check=False).returncode


def _fixture_diff_summary() -> None:
    result = subprocess.run(
        ["git", "diff", "--stat", "--", "tests/fixtures/llm", "tests/fixtures/embeddings"],
        cwd=PROJECT_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    untracked = subprocess.run(
        [
            "git",
            "ls-files",
            "--others",
            "--exclude-standard",
            "tests/fixtures/llm",
            "tests/fixtures/embeddings",
        ],
        cwd=PROJECT_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    if result.stdout.strip():
        print("\nModified replay fixtures:")
        print(result.stdout.rstrip())
    new_files = [line for line in untracked.stdout.splitlines() if line.strip()]
    if new_files:
        print(f"\nNew replay fixtures ({len(new_files)}):")
        for path in new_files[:20]:
            print(f"  {path}")
        if len(new_files) > 20:
            print(f"  ... and {len(new_files) - 20} more")


def cmd_record(args: argparse.Namespace) -> int:
    _ensure_not_ci()

    if not args.skip_preflight:
        print("==> Preflight: pure unit tests (no replay, no integration)")
        code = _run_pytest(["tests/unit/", "-m", "not replay and not integration", "-q"])
        if code != 0:
            print(
                "\nPreflight failed. Fix pure unit tests before recording fixtures, "
                "or pass --skip-preflight.",
                file=sys.stderr,
            )
            return code

    scopes: list[tuple[str, list[str]]] = []
    if args.replay_only:
        scopes.append(("unit replay", ["tests/unit/", "-m", "replay", "-q"]))
    elif args.integration_only:
        scopes.append(("integration", ["-m", "integration", "-q"]))
    else:
        scopes.extend(
            [
                ("unit replay", ["tests/unit/", "-m", "replay", "-q"]),
                ("integration", ["-m", "integration", "-q"]),
            ]
        )

    for label, pytest_args in scopes:
        print(f"\n==> Recording missing fixtures: {label}")
        code = _run_pytest(
            pytest_args,
            env={"AGENTMEM_FIXTURE_MODE": RECORD_MISSING},
        )
        if code != 0:
            print(
                f"\nRecording failed during {label}. "
                "Fix failing tests/assertions, then re-run `uv run record-fixtures`.",
                file=sys.stderr,
            )
            return code

    if not args.skip_verify:
        print("\n==> Verify: recorded scope in replay mode")
        verify_args = ["tests/unit/", "-m", "replay", "-q"]
        if args.integration_only:
            verify_args = ["-m", "integration", "-q"]
        elif not args.replay_only:
            verify_args = ["-q"]
        code = _run_pytest(verify_args, env={"AGENTMEM_FIXTURE_MODE": REPLAY})
        if code != 0:
            print(
                "\nReplay verification failed. Update test expectations or re-record, "
                "then run `uv run verify-fixtures`.",
                file=sys.stderr,
            )
            return code

    _fixture_diff_summary()
    print(
        "\nNext steps:\n"
        "  1. Review fixture diff above and commit fixtures with code changes\n"
        "  2. uv run pytest -q                      # full suite; writes prune manifest\n"
        "  3. uv run prune-fixtures                 # preview orphans (dry-run)\n"
        "  4. uv run prune-fixtures --apply         # move orphans to .prune-trash/ (recoverable)\n"
        "  5. uv run restore-fixtures --latest      # undo step 4 if needed",
    )
    return 0


def cmd_verify(args: argparse.Namespace) -> int:
    if args.replay_only:
        print("==> Verify replay fixtures (unit replay)")
        return _run_pytest(
            ["tests/unit/", "-m", "replay", "-q"], env={"AGENTMEM_FIXTURE_MODE": REPLAY}
        )
    if args.integration_only:
        print("==> Verify replay fixtures (integration)")
        return _run_pytest(["-m", "integration", "-q"], env={"AGENTMEM_FIXTURE_MODE": REPLAY})
    print("==> Verify replay fixtures (unit replay + integration)")
    code = _run_pytest(["tests/unit/", "-m", "replay", "-q"], env={"AGENTMEM_FIXTURE_MODE": REPLAY})
    if code != 0:
        return code
    return _run_pytest(["-m", "integration", "-q"], env={"AGENTMEM_FIXTURE_MODE": REPLAY})


def cmd_prune(args: argparse.Namespace) -> int:
    if args.run_tests:
        print("==> Running full test suite to refresh access manifest")
        code = _run_pytest(["-q"], env={"AGENTMEM_FIXTURE_MODE": REPLAY})
        if code != 0:
            print(
                "\nFull pytest run failed; manifest may be incomplete. Fix tests first.",
                file=sys.stderr,
            )
            return code

    manifest = load_replay_access_manifest()
    if manifest is None:
        print(
            f"No manifest at {REPLAY_ACCESS_MANIFEST.relative_to(PROJECT_ROOT)}.\n"
            "Run a green `uv run pytest -q` first, or `uv run prune-fixtures --run-tests`.",
            file=sys.stderr,
        )
        return 1

    ready, reason = manifest_is_prune_ready(manifest)
    if not ready and not args.force:
        print(
            f"Manifest is not safe to prune: {reason}.\n"
            f"({REPLAY_ACCESS_MANIFEST.relative_to(PROJECT_ROOT)})\n"
            "Run a green full-suite `uv run pytest -q`, or pass --force (unsafe).",
            file=sys.stderr,
        )
        return 1

    accessed = accessed_from_manifest(manifest)
    unused = unused_replay_fixtures(accessed)
    if not unused:
        print("No unused replay fixtures.")
        return 0

    print(f"Unused replay fixtures ({len(unused)}):")
    print(format_unused(unused))

    if not args.apply:
        print(
            "\nDry run: no files moved. "
            "Pass --apply to move orphans into tests/fixtures/.prune-trash/ "
            "after a green full-suite `uv run pytest -q`.",
        )
        return 0

    trash_session = move_paths_to_trash(unused)
    rel_trash = trash_session.relative_to(PROJECT_ROOT)
    print(
        f"\nMoved {len(unused)} unused replay fixture(s) to {rel_trash}/ "
        "(not deleted; recover with `uv run restore-fixtures --latest`)."
    )

    if args.permanently_delete:
        removed = 0
        for kind in ("llm", "embeddings"):
            kind_dir = trash_session / kind
            if not kind_dir.is_dir():
                continue
            for path in kind_dir.glob("*.json"):
                path.unlink()
                removed += 1
        manifest_path = trash_session / "manifest.json"
        if manifest_path.exists():
            manifest_path.unlink()
        for kind in ("llm", "embeddings"):
            kind_dir = trash_session / kind
            if kind_dir.is_dir() and not any(kind_dir.iterdir()):
                kind_dir.rmdir()
        if not any(trash_session.iterdir()):
            trash_session.rmdir()
        print(f"Permanently deleted {removed} moved fixture(s) from {rel_trash}/.")

    if args.verify_after:
        print("\n==> Verifying replay fixtures after prune")
        code = _run_pytest(["-q"], env={"AGENTMEM_FIXTURE_MODE": REPLAY})
        if code != 0:
            print(
                f"\nVerification failed after prune. Restore from trash:\n"
                f"  uv run restore-fixtures --session {rel_trash.name}",
                file=sys.stderr,
            )
            return code

    return 0


def cmd_restore(args: argparse.Namespace) -> int:
    sessions = list_prune_trash_sessions()
    if not sessions:
        print(f"No trash sessions under {PRUNE_TRASH_ROOT.relative_to(PROJECT_ROOT)}/.")
        return 1

    if args.latest:
        session = sessions[0]
    elif args.session:
        session = PRUNE_TRASH_ROOT / args.session
        if not session.is_dir():
            print(f"Unknown trash session: {args.session}", file=sys.stderr)
            print("Available sessions:")
            for candidate in sessions:
                print(f"  {candidate.name}")
            return 1
    else:
        print("Available trash sessions (newest first):")
        for candidate in sessions:
            manifest = candidate / "manifest.json"
            count = "?"
            if manifest.exists():
                import json

                count = str(json.loads(manifest.read_text(encoding="utf-8")).get("count", "?"))
            print(f"  {candidate.name}  ({count} files)")
        print("\nPass --latest or --session YYYYMMDDTHHMMSSZ")
        return 1

    restored, skipped = restore_prune_trash_session(session, overwrite=args.overwrite)
    print(
        f"Restored {restored} fixture(s) from {session.name}/ "
        f"({skipped} skipped because destination already exists)."
    )
    if skipped and not args.overwrite:
        print("Re-run with --overwrite to replace existing files.")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Manage agentmem LLM/embedding replay fixtures.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    record = subparsers.add_parser(
        "record",
        help="Record missing replay fixtures (unit replay + integration).",
    )
    record.add_argument(
        "--skip-preflight",
        action="store_true",
        help="Skip pure unit test preflight.",
    )
    record.add_argument(
        "--skip-verify",
        action="store_true",
        help="Skip post-record replay verification.",
    )
    record.add_argument(
        "--replay-only",
        action="store_true",
        help="Record only unit replay tests (~2 min).",
    )
    record.add_argument(
        "--integration-only",
        action="store_true",
        help="Record only integration tests (~5 min, needs live API).",
    )
    record.set_defaults(func=cmd_record)

    prune = subparsers.add_parser(
        "prune",
        help="List or move llm/embeddings JSON not in the access manifest.",
    )
    prune.add_argument(
        "--apply",
        action="store_true",
        help="Move listed orphans to tests/fixtures/.prune-trash/ (recoverable).",
    )
    prune.add_argument(
        "--run-tests",
        action="store_true",
        help="Run full pytest in replay mode before pruning.",
    )
    prune.add_argument(
        "--verify-after",
        action="store_true",
        help="Run full pytest after --apply to confirm nothing required was moved.",
    )
    prune.add_argument(
        "--force",
        action="store_true",
        help="Prune even if manifest was not from a green full-suite run.",
    )
    prune.add_argument(
        "--permanently-delete",
        action="store_true",
        help="After --apply, also delete files from trash (irreversible).",
    )
    prune.set_defaults(func=cmd_prune)

    verify = subparsers.add_parser(
        "verify",
        help="Verify replay fixtures load in replay mode.",
    )
    verify.add_argument(
        "--replay-only",
        action="store_true",
        help="Verify only unit replay tests.",
    )
    verify.add_argument(
        "--integration-only",
        action="store_true",
        help="Verify only integration tests.",
    )
    verify.set_defaults(func=cmd_verify)

    restore = subparsers.add_parser(
        "restore",
        help="Restore replay fixtures moved by prune-fixtures --apply.",
    )
    restore.add_argument(
        "--latest",
        action="store_true",
        help="Restore the most recent trash session.",
    )
    restore.add_argument(
        "--session",
        help="Trash session directory name (YYYYMMDDTHHMMSSZ).",
    )
    restore.add_argument(
        "--overwrite",
        action="store_true",
        help="Replace existing fixture files when restoring.",
    )
    restore.set_defaults(func=cmd_restore)

    return parser


def _parse_for(command: str, argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = build_parser()
    args = parser.parse_args([command, *(argv if argv is not None else sys.argv[1:])])
    if args.command == "record" and args.replay_only and args.integration_only:
        parser.error("--replay-only and --integration-only are mutually exclusive")
    if args.command == "verify" and args.replay_only and args.integration_only:
        parser.error("--replay-only and --integration-only are mutually exclusive")
    return args


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)
    if args.command == "record" and args.replay_only and args.integration_only:
        parser.error("--replay-only and --integration-only are mutually exclusive")
    if args.command == "verify" and args.replay_only and args.integration_only:
        parser.error("--replay-only and --integration-only are mutually exclusive")
    return args.func(args)


def record_main() -> None:
    raise SystemExit(cmd_record(_parse_for("record")))


def prune_main() -> None:
    raise SystemExit(cmd_prune(_parse_for("prune")))


def verify_main() -> None:
    raise SystemExit(cmd_verify(_parse_for("verify")))


def restore_main() -> None:
    raise SystemExit(cmd_restore(_parse_for("restore")))


if __name__ == "__main__":
    raise SystemExit(main())
