"""Tests for Brahma — the central LangGraph orchestrator."""

from vishwakarma.graph import Brahma
from vishwakarma.agents.maya import MayaAgent
from vishwakarma.agents.hanuman import HanumanAgent
from vishwakarma.state import WorkflowState


def test_brahma_sequential_workflow():
    """Brahma should execute Maya → Hanuman → Final State in sequence."""
    brahma = Brahma(design_agent=MayaAgent(), coding_agent=HanumanAgent())
    result = brahma.run("Build a calculator")

    assert result["requirement"] == "Build a calculator"
    assert "plan" in result
    assert "Implementation Plan" in result["plan"]
    assert "Build a calculator" in result["plan"]
    assert "implementation" in result
    assert "Implementation Result" in result["implementation"]
    assert result["plan"] in result["implementation"]


def test_brahma_with_custom_mock_agents():
    """Brahma should work with any AgentBackend-compatible objects."""
    class MockDesign:
        def run(self, task: str, context: dict) -> str:
            return f"PLAN: {task}"

    class MockCoding:
        def run(self, task: str, context: dict) -> str:
            return f"CODE: {task}"

    brahma = Brahma(design_agent=MockDesign(), coding_agent=MockCoding())
    result = brahma.run("test requirement")

    assert result["requirement"] == "test requirement"
    assert result["plan"] == "PLAN: test requirement"
    assert result["implementation"] == "CODE: PLAN: test requirement"


def test_brahma_dependency_injection_swap():
    """Swapping agents should not require changing Brahma's graph logic."""
    # First run with default mock agents
    brahma1 = Brahma(design_agent=MayaAgent(), coding_agent=HanumanAgent())
    result1 = brahma1.run("test")

    # Second run with custom mock agents
    class CustomDesign:
        def run(self, task: str, context: dict) -> str:
            return "custom plan"

    class CustomCoding:
        def run(self, task: str, context: dict) -> str:
            return "custom implementation"

    brahma2 = Brahma(design_agent=CustomDesign(), coding_agent=CustomCoding())
    result2 = brahma2.run("test")

    # Same input, different agents, different outputs
    assert result1["plan"] != result2["plan"]
    assert result1["implementation"] != result2["implementation"]
    assert result2["plan"] == "custom plan"
    assert result2["implementation"] == "custom implementation"


def test_brahma_preserves_requirement_in_state():
    """The requirement should be preserved through the workflow."""
    brahma = Brahma(design_agent=MayaAgent(), coding_agent=HanumanAgent())
    result = brahma.run("Build a REST API")

    # Requirement should be unchanged
    assert result["requirement"] == "Build a REST API"
    # Maya should have used it
    assert "Build a REST API" in result["plan"]
    # Hanuman should have received it via the plan
    assert "Build a REST API" in result["implementation"]


def test_brahma_workflow_state_type():
    """The result should be a WorkflowState-compatible dict."""
    brahma = Brahma(design_agent=MayaAgent(), coding_agent=HanumanAgent())
    result = brahma.run("test")

    assert "requirement" in result
    assert "plan" in result
    assert "implementation" in result