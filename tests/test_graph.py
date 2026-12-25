"""Tests for Brahma — the central LangGraph orchestrator."""

import pytest

from vishwakarma.graph import Brahma
from vishwakarma.agents.maya import MayaAgent
from vishwakarma.agents.vishnu import VishnuAgent
from vishwakarma.agents.base import AgentResult


# --- Happy-path tests ---


def test_brahma_sequential_workflow():
    """Brahma should execute Maya → Vishnu → Final State in sequence."""
    brahma = Brahma(design_agent=MayaAgent(), coding_agent=VishnuAgent())
    result = brahma.run("Build a calculator")

    assert result["requirement"] == "Build a calculator"
    assert "Implementation Plan" in result["plan"]
    assert "Build a calculator" in result["plan"]
    assert "Implementation Result" in result["implementation"]
    assert result["plan"] in result["implementation"]


def test_brahma_successful_workflow_status():
    """A successful workflow should end with status 'completed'."""
    brahma = Brahma(design_agent=MayaAgent(), coding_agent=VishnuAgent())
    result = brahma.run("Build a calculator")

    assert result["status"] == "completed"
    assert result["error"] == ""
    assert result["failed_agent"] == ""


def test_brahma_with_custom_mock_agents():
    """Brahma should work with any AgentBackend-compatible objects."""
    class MockDesign:
        def run(self, task: str, context: dict) -> AgentResult:
            return AgentResult(success=True, output=f"PLAN: {task}")

    class MockCoding:
        def run(self, task: str, context: dict) -> AgentResult:
            return AgentResult(success=True, output=f"CODE: {task}")

    brahma = Brahma(design_agent=MockDesign(), coding_agent=MockCoding())
    result = brahma.run("test requirement")

    assert result["requirement"] == "test requirement"
    assert result["plan"] == "PLAN: test requirement"
    assert result["implementation"] == "CODE: PLAN: test requirement"
    assert result["status"] == "completed"


def test_brahma_dependency_injection_swap():
    """Swapping agents should not require changing Brahma's graph logic."""
    brahma1 = Brahma(design_agent=MayaAgent(), coding_agent=VishnuAgent())
    result1 = brahma1.run("test")

    class CustomDesign:
        def run(self, task: str, context: dict) -> AgentResult:
            return AgentResult(success=True, output="custom plan")

    class CustomCoding:
        def run(self, task: str, context: dict) -> AgentResult:
            return AgentResult(success=True, output="custom implementation")

    brahma2 = Brahma(design_agent=CustomDesign(), coding_agent=CustomCoding())
    result2 = brahma2.run("test")

    assert result1["plan"] != result2["plan"]
    assert result1["implementation"] != result2["implementation"]
    assert result2["plan"] == "custom plan"
    assert result2["implementation"] == "custom implementation"


def test_brahma_preserves_requirement_in_state():
    """The requirement should be preserved through the workflow."""
    brahma = Brahma(design_agent=MayaAgent(), coding_agent=VishnuAgent())
    result = brahma.run("Build a REST API")

    assert result["requirement"] == "Build a REST API"
    assert "Build a REST API" in result["plan"]
    assert "Build a REST API" in result["implementation"]


def test_brahma_workflow_state_fields():
    """The result should contain all WorkflowState fields."""
    brahma = Brahma(design_agent=MayaAgent(), coding_agent=VishnuAgent())
    result = brahma.run("test")

    for field in ("requirement", "plan", "implementation", "status", "error", "failed_agent"):
        assert field in result


# --- Conditional routing: Maya fails → Vishnu skipped ---


def test_brahma_maya_failure_skips_vishnu():
    """When Maya fails, Vishnu should never be invoked."""
    vishnu_called = {"value": False}

    class FailingDesign:
        def run(self, task: str, context: dict) -> AgentResult:
            return AgentResult(success=False, output="", error="design failed")

    class TrackingVishnu:
        def run(self, task: str, context: dict) -> AgentResult:
            vishnu_called["value"] = True
            return AgentResult(success=True, output="should not reach here")

    brahma = Brahma(design_agent=FailingDesign(), coding_agent=TrackingVishnu())
    result = brahma.run("test requirement")

    assert vishnu_called["value"] is False
    assert result["status"] == "failed"
    assert result["failed_agent"] == "maya"
    assert "design failed" in result["error"]
    assert result["plan"] == ""


def test_brahma_maya_exception_skips_vishnu():
    """When Maya raises an exception, Vishnu should never be invoked."""
    vishnu_called = {"value": False}

    class RaisingDesign:
        def run(self, task: str, context: dict) -> AgentResult:
            raise RuntimeError("design agent crashed")

    class TrackingVishnu:
        def run(self, task: str, context: dict) -> AgentResult:
            vishnu_called["value"] = True
            return AgentResult(success=True, output="should not reach here")

    brahma = Brahma(design_agent=RaisingDesign(), coding_agent=TrackingVishnu())
    result = brahma.run("test requirement")

    assert vishnu_called["value"] is False
    assert result["status"] == "failed"
    assert result["failed_agent"] == "maya"
    assert "RuntimeError" in result["error"]


# --- Conditional routing: Vishnu fails ---


def test_brahma_vishnu_failure_status():
    """When Vishnu fails (AgentResult), status should be 'failed'."""
    class MockDesign:
        def run(self, task: str, context: dict) -> AgentResult:
            return AgentResult(success=True, output="a plan")

    class FailingVishnu:
        def run(self, task: str, context: dict) -> AgentResult:
            return AgentResult(success=False, output="", error="coding failed")

    brahma = Brahma(design_agent=MockDesign(), coding_agent=FailingVishnu())
    result = brahma.run("test requirement")

    assert result["status"] == "failed"
    assert result["failed_agent"] == "vishnu"
    assert "coding failed" in result["error"]
    assert result["implementation"] == ""
    assert result["plan"] == "a plan"


def test_brahma_vishnu_exception_status():
    """When Vishnu raises an exception, status should be 'failed'."""
    class MockDesign:
        def run(self, task: str, context: dict) -> AgentResult:
            return AgentResult(success=True, output="a plan")

    class RaisingVishnu:
        def run(self, task: str, context: dict) -> AgentResult:
            raise RuntimeError("coding agent crashed")

    brahma = Brahma(design_agent=MockDesign(), coding_agent=RaisingVishnu())
    result = brahma.run("test requirement")

    assert result["status"] == "failed"
    assert result["failed_agent"] == "vishnu"
    assert "RuntimeError" in result["error"]


# --- Input validation ---


def test_brahma_rejects_empty_requirement():
    """Brahma.run should reject an empty requirement."""
    brahma = Brahma(design_agent=MayaAgent(), coding_agent=VishnuAgent())
    with pytest.raises(ValueError, match="non-empty string"):
        brahma.run("")


def test_brahma_rejects_none_requirement():
    """Brahma.run should reject None as a requirement."""
    brahma = Brahma(design_agent=MayaAgent(), coding_agent=VishnuAgent())
    with pytest.raises(ValueError, match="non-empty string"):
        brahma.run(None)  # type: ignore[arg-type]


def test_brahma_rejects_non_string_requirement():
    """Brahma.run should reject a non-string requirement."""
    brahma = Brahma(design_agent=MayaAgent(), coding_agent=VishnuAgent())
    with pytest.raises(ValueError, match="non-empty string"):
        brahma.run(123)  # type: ignore[arg-type]


def test_brahma_rejects_none_design_agent():
    """Brahma should reject None as design_agent."""
    with pytest.raises(TypeError, match="AgentBackend"):
        Brahma(design_agent=None, coding_agent=VishnuAgent())  # type: ignore[arg-type]


def test_brahma_rejects_none_coding_agent():
    """Brahma should reject None as coding_agent."""
    with pytest.raises(TypeError, match="AgentBackend"):
        Brahma(design_agent=MayaAgent(), coding_agent=None)  # type: ignore[arg-type]


def test_brahma_rejects_non_agent_objects():
    """Brahma should reject objects that don't satisfy AgentBackend."""
    with pytest.raises(TypeError, match="AgentBackend"):
        Brahma(design_agent="not an agent", coding_agent=VishnuAgent())  # type: ignore[arg-type]