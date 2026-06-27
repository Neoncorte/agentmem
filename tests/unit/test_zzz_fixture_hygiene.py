"""Guard against orphaned files under tests/fixtures/.

Collected late (zzz prefix) so replay tracking sees all earlier tests first.
"""

from tests.fixture_hygiene import (
    REPLAY_ACCESSED,
    format_unused,
    is_full_suite_run,
    unused_document_fixtures,
    unused_expected_fixtures,
    unused_replay_fixtures,
)


def test_no_unreferenced_document_fixtures():
    unused = unused_document_fixtures()
    assert not unused, "Unreferenced document fixtures:\n" + format_unused(unused)


def test_no_unreferenced_expected_fixtures():
    unused = unused_expected_fixtures()
    assert not unused, "Unreferenced expected fixtures:\n" + format_unused(unused)


def test_no_unused_replay_fixtures(pytestconfig):
    if not is_full_suite_run(pytestconfig):
        import pytest

        pytest.skip("replay fixture hygiene requires a full-suite run: uv run pytest")

    unused = unused_replay_fixtures(REPLAY_ACCESSED)
    assert not unused, "Unused replay fixtures:\n" + format_unused(unused)
