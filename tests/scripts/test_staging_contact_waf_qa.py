import argparse
from datetime import datetime, timezone

import pytest
from scripts.staging_contact_waf_qa import MAX_ATTEMPTS, build_message, parse_count, timestamps_in_minute


@pytest.mark.parametrize("count", ["1", "10", str(MAX_ATTEMPTS)])
def test_parse_count_accepts_allowed_attempt_counts(count):
    assert parse_count(count) == int(count)


@pytest.mark.parametrize("count", ["0", str(MAX_ATTEMPTS + 1), "many"])
def test_parse_count_rejects_invalid_attempt_counts(count):
    with pytest.raises(argparse.ArgumentTypeError):
        parse_count(count)


def test_build_message_includes_prefix_sequence_and_timestamp():
    sent_at = datetime(2026, 12, 4, 20, 51, 15, tzinfo=timezone.utc)

    message = build_message("WAF QA:", 3, 15, sent_at)

    assert message.startswith("WAF QA:\n\nWAF QA test from GC Notify staging.")
    assert "Submission 3/15." in message
    assert "Generated at 2026-12-04 20:51:15 UTC (+0000)." in message


def test_timestamps_in_minute_rejects_submission_that_crosses_minute_boundary():
    submission_started_at = datetime(2026, 12, 4, 20, 51, 59, tzinfo=timezone.utc)
    response_received_at = datetime(2026, 12, 4, 20, 52, 0, tzinfo=timezone.utc)

    assert not timestamps_in_minute("2026-12-04 20:51", submission_started_at, response_received_at)
