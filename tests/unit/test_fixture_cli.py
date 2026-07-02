import pytest

from agentmem.devtools.fixture_cli import (
    build_parser,
    main,
)


def test_parser_record_command():
    args = build_parser().parse_args(["record", "--replay-only"])
    assert args.command == "record"
    assert args.replay_only is True


def test_parser_prune_defaults_to_dry_run():
    args = build_parser().parse_args(["prune"])
    assert args.command == "prune"
    assert args.apply is False
    assert args.permanently_delete is False


def test_parser_restore_latest():
    args = build_parser().parse_args(["restore", "--latest"])
    assert args.command == "restore"
    assert args.latest is True


def test_record_rejects_conflicting_scopes():
    with pytest.raises(SystemExit):
        main(["record", "--replay-only", "--integration-only"])
