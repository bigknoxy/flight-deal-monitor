"""Test that datetime.now(timezone.utc) is replaced with timezone-aware datetime.now(timezone.utc)."""

import datetime
import pytest


def test_no_utcnow_in_source():
    """Verify the codebase uses timezone-aware datetime instead of utcnow."""
    import subprocess
    result = subprocess.run(
        ["grep", "-rn", "datetime\\.utcnow()", "--include=*.py", "app/"],
        capture_output=True,
        text=True,
    )
    # After the fix, there should be NO occurrences of datetime.now(timezone.utc) in app/
    assert result.returncode != 0 or result.stdout.strip() == "", (
        f"Found {len(result.stdout.strip().splitlines())} occurrences of datetime.now(timezone.utc) in app/\n"
        "All should be replaced with datetime.now(timezone.utc)"
    )


def test_timezone_aware_now_works():
    """Demonstrate that datetime.now(timezone.utc) is the correct replacement."""
    now = datetime.datetime.now(datetime.timezone.utc)
    assert now.tzinfo is not None
    assert str(now.tzinfo) == "UTC"
    # Verify it gives a reasonable current time
    assert now.year >= 2024
