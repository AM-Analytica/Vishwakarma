"""Agent backend protocol for Vishwakarma.

Defines the minimal AgentBackend protocol that all agents must satisfy.
This protocol enables dependency injection — mock agents can be replaced
with real implementations without changing the orchestration logic.
"""

from typing import Protocol, runtime_checkable


@runtime_checkable
class AgentBackend(Protocol):
    """Protocol for agent backends used by the Brahma orchestrator.

    Any object with a compatible `run` method satisfies this protocol.
    No inheritance required — structural subtyping (duck typing).
    """

    def run(self, task: str, context: dict) -> str:
        """Process a task and return a result string.

        Args:
            task: The input task (requirement for Maya, plan for Hanuman).
            context: Additional context from the workflow state.

        Returns:
            A string result (plan for Maya, implementation for Hanuman).
        """
        ...