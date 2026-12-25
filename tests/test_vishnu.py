"""Tests for Vishnu — the mock coding agent."""

from vishwakarma.agents.vishnu import VishnuAgent
from vishwakarma.agents.base import AgentBackend, AgentResult


def test_vishnu_returns_agent_result():
    """Vishnu should return an AgentResult with success=True."""
    vishnu = VishnuAgent()
    result = vishnu.run("Step 1: Do X\nStep 2: Do Y", {})
    assert isinstance(result, AgentResult)
    assert result.success is True


def test_vishnu_returns_implementation():
    """Vishnu's output should contain 'Implementation Result'."""
    vishnu = VishnuAgent()
    result = vishnu.run("Step 1: Do X\nStep 2: Do Y", {})
    assert "Implementation Result" in result.output


def test_vishnu_includes_plan():
    """Vishnu's output should reference the input plan."""
    vishnu = VishnuAgent()
    result = vishnu.run("Step 1: Do X\nStep 2: Do Y", {})
    assert "Do X" in result.output
    assert "Do Y" in result.output


def test_vishnu_reports_complete():
    """Vishnu's output should report completion status."""
    vishnu = VishnuAgent()
    result = vishnu.run("test plan", {})
    assert "Complete" in result.output


def test_vishnu_error_is_none_on_success():
    """Vishnu's error should be None on success."""
    vishnu = VishnuAgent()
    result = vishnu.run("test", {})
    assert result.error is None


def test_vishnu_satisfies_agent_backend_protocol():
    """VishnuAgent should satisfy the AgentBackend protocol."""
    vishnu = VishnuAgent()
    assert isinstance(vishnu, AgentBackend)