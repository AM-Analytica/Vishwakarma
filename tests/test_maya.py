"""Tests for Maya — the mock design agent."""

from vishwakarma.agents.maya import MayaAgent
from vishwakarma.agents.base import AgentBackend


def test_maya_returns_plan():
    """Maya should return a string containing 'Implementation Plan'."""
    maya = MayaAgent()
    result = maya.run("Build a calculator", {})
    assert isinstance(result, str)
    assert "Implementation Plan" in result


def test_maya_includes_requirement():
    """Maya's plan should reference the input requirement."""
    maya = MayaAgent()
    result = maya.run("Build a web server", {})
    assert "Build a web server" in result


def test_maya_has_planning_steps():
    """Maya's plan should contain structured planning steps."""
    maya = MayaAgent()
    result = maya.run("test requirement", {})
    assert "1." in result
    assert "2." in result
    assert "3." in result


def test_maya_satisfies_agent_backend_protocol():
    """MayaAgent should satisfy the AgentBackend protocol."""
    maya = MayaAgent()
    assert isinstance(maya, AgentBackend)