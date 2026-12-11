"""Tests for the CLI."""

from io import StringIO
from contextlib import redirect_stdout

import pytest

from vishwakarma.cli import main, cli


def test_cli_runs_requirement():
    """The CLI should process a requirement and print output."""
    captured = StringIO()
    with redirect_stdout(captured):
        result = main(["test requirement"])

    output = captured.getvalue()
    assert "Vishwakarma" in output
    assert "Maya" in output
    assert "Hanuman" in output
    assert "completed" in output
    assert result["requirement"] == "test requirement"
    assert "plan" in result
    assert "implementation" in result


def test_cli_handles_special_chars():
    """The CLI should handle requirements with special characters."""
    captured = StringIO()
    with redirect_stdout(captured):
        result = main(["Build a 'quote' & <test>"])

    assert result["requirement"] == "Build a 'quote' & <test>"


def test_cli_returns_zero_on_success():
    """The CLI should return 0 when the workflow succeeds."""
    captured = StringIO()
    with redirect_stdout(captured):
        exit_code = cli(["test requirement"])

    assert exit_code == 0


def test_cli_returns_nonzero_on_failure():
    """The CLI should return 1 when the workflow fails."""
    import vishwakarma.cli as cli_module
    from vishwakarma.agents.base import AgentResult
    from vishwakarma.agents.hanuman import HanumanAgent

    class FailingDesign:
        def run(self, task: str, context: dict) -> AgentResult:
            return AgentResult(success=False, output="", error="failed")

    original_brahma = cli_module.Brahma
    try:
        cli_module.Brahma = lambda **kw: original_brahma(
            design_agent=FailingDesign(), coding_agent=HanumanAgent()
        )
        captured = StringIO()
        with redirect_stdout(captured):
            exit_code = cli(["test requirement"])
    finally:
        cli_module.Brahma = original_brahma

    assert exit_code == 1


def test_cli_no_arguments():
    """The CLI with no arguments should raise SystemExit (argparse)."""
    with pytest.raises(SystemExit):
        main([])


# --- --maya option tests ---


def test_cli_maya_mock_default():
    """The CLI should default to mock Maya."""
    captured = StringIO()
    with redirect_stdout(captured):
        result = main(["test requirement"])
    assert result["status"] == "completed"
    assert "Implementation Plan" in result["plan"]


def test_cli_maya_mock_explicit():
    """The CLI with --maya mock should use the mock Maya."""
    captured = StringIO()
    with redirect_stdout(captured):
        result = main(["--maya", "mock", "test requirement"])
    assert result["status"] == "completed"
    assert "Implementation Plan" in result["plan"]


def test_cli_maya_llm_no_key(monkeypatch):
    """The CLI with --maya llm but no API key should fail gracefully."""
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    captured = StringIO()
    with redirect_stdout(captured):
        result = main(["--maya", "llm", "test requirement"])

    output = captured.getvalue()
    assert result["status"] == "failed"
    assert "dev-mode" in result["error"] or "API key" in result["error"]
    assert "Error" in output or "dev-mode" in output


def test_cli_maya_invalid_choice():
    """The CLI with invalid --maya value should raise SystemExit."""
    with pytest.raises(SystemExit):
        main(["--maya", "invalid", "test requirement"])