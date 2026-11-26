"""Tests for Maya — the mock design agent."""

from vishwakarma.agents.maya import MayaAgent
from vishwakarma.agents.base import AgentBackend, AgentResult


def test_maya_returns_agent_result():
    """Maya should return an AgentResult with success=True."""
    maya = MayaAgent()
    result = maya.run("Build a calculator", {})
    assert isinstance(result, AgentResult)
    assert result.success is True


def test_maya_returns_plan():
    """Maya's output should contain 'Implementation Plan'."""
    maya = MayaAgent()
    result = maya.run("Build a calculator", {})
    assert "Implementation Plan" in result.output


def test_maya_includes_requirement():
    """Maya's output should reference the input requirement."""
    maya = MayaAgent()
    result = maya.run("Build a web server", {})
    assert "Build a web server" in result.output


def test_maya_has_planning_steps():
    """Maya's output should contain structured planning steps."""
    maya = MayaAgent()
    result = maya.run("test requirement", {})
    assert "1." in result.output
    assert "2." in result.output
    assert "3." in result.output


def test_maya_error_is_none_on_success():
    """Maya's error should be None on success."""
    maya = MayaAgent()
    result = maya.run("test", {})
    assert result.error is None


def test_maya_satisfies_agent_backend_protocol():
    """MayaAgent should satisfy the AgentBackend protocol."""
    maya = MayaAgent()
    assert isinstance(maya, AgentBackend)