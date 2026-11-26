"""Tests for the CLI."""

import sys
from io import StringIO
from contextlib import redirect_stdout

from vishwakarma.cli import main


def test_cli_runs_requirement():
    """The CLI should process a requirement and print output."""
    captured = StringIO()
    with redirect_stdout(captured):
        result = main(["test requirement"])

    output = captured.getvalue()
    assert "Vishwakarma" in output
    assert "Maya" in output
    assert "Hanuman" in output
    assert result["requirement"] == "test requirement"
    assert "plan" in result
    assert "implementation" in result


def test_cli_handles_special_chars():
    """The CLI should handle requirements with special characters."""
    captured = StringIO()
    with redirect_stdout(captured):
        result = main(["Build a 'quote' & <test>"])

    assert result["requirement"] == "Build a 'quote' & <test>"