"""Tests for Hanuman — the mock coding agent."""

from vishwakarma.agents.hanuman import HanumanAgent
from vishwakarma.agents.base import AgentBackend, AgentResult


def test_hanuman_returns_agent_result():
    """Hanuman should return an AgentResult with success=True."""
    hanuman = HanumanAgent()
    result = hanuman.run("Step 1: Do X\nStep 2: Do Y", {})
    assert isinstance(result, AgentResult)
    assert result.success is True


def test_hanuman_returns_implementation():
    """Hanuman's output should contain 'Implementation Result'."""
    hanuman = HanumanAgent()
    result = hanuman.run("Step 1: Do X\nStep 2: Do Y", {})
    assert "Implementation Result" in result.output


def test_hanuman_includes_plan():
    """Hanuman's output should reference the input plan."""
    hanuman = HanumanAgent()
    result = hanuman.run("Step 1: Do X\nStep 2: Do Y", {})
    assert "Do X" in result.output
    assert "Do Y" in result.output


def test_hanuman_reports_complete():
    """Hanuman's output should report completion status."""
    hanuman = HanumanAgent()
    result = hanuman.run("test plan", {})
    assert "Complete" in result.output


def test_hanuman_error_is_none_on_success():
    """Hanuman's error should be None on success."""
    hanuman = HanumanAgent()
    result = hanuman.run("test", {})
    assert result.error is None


def test_hanuman_satisfies_agent_backend_protocol():
    """HanumanAgent should satisfy the AgentBackend protocol."""
    hanuman = HanumanAgent()
    assert isinstance(hanuman, AgentBackend)