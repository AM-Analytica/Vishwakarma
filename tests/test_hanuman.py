"""Tests for Hanuman — the mock coding agent."""

from vishwakarma.agents.hanuman import HanumanAgent
from vishwakarma.agents.base import AgentBackend


def test_hanuman_returns_implementation():
    """Hanuman should return a string containing 'Implementation Result'."""
    hanuman = HanumanAgent()
    result = hanuman.run("Step 1: Do X\nStep 2: Do Y", {})
    assert isinstance(result, str)
    assert "Implementation Result" in result


def test_hanuman_includes_plan():
    """Hanuman's result should reference the input plan."""
    hanuman = HanumanAgent()
    result = hanuman.run("Step 1: Do X\nStep 2: Do Y", {})
    assert "Do X" in result
    assert "Do Y" in result


def test_hanuman_reports_complete():
    """Hanuman's result should report completion status."""
    hanuman = HanumanAgent()
    result = hanuman.run("test plan", {})
    assert "Complete" in result


def test_hanuman_satisfies_agent_backend_protocol():
    """HanumanAgent should satisfy the AgentBackend protocol."""
    hanuman = HanumanAgent()
    assert isinstance(hanuman, AgentBackend)