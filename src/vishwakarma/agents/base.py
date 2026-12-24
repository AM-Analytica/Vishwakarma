"""Agent backend protocol and result type for Vishwakarma.

Defines the minimal AgentBackend protocol and AgentResult dataclass.
The protocol enables dependency injection — mock agents can be replaced
with real implementations without changing the orchestration logic.
AgentResult provides a structured return that conveys success or failure.
"""

from dataclasses import dataclass, field
from typing import Protocol, runtime_checkable


@dataclass
class AgentResult:
    """Result returned by an agent backend.

    Attributes:
        success: Whether the agent completed its task successfully.
        output: The agent's output string (plan or implementation).
            Empty string on failure.
        error: Human-readable error message on failure, None on success.
            Must not contain credentials or secrets — use a sanitized
            message when wrapping exceptions from external services.
    """

    success: bool
    output: str
    error: str | None = None
    metadata: dict = field(default_factory=dict)


@runtime_checkable
class AgentBackend(Protocol):
    """Protocol for agent backends used by the Brahma orchestrator.

    Any object with a compatible `run` method satisfies this protocol.
    No inheritance required — structural subtyping (duck typing).
    """

    def run(self, task: str, context: dict) -> AgentResult:
        """Process a task and return an AgentResult.

        Args:
            task: The input task (requirement for Maya, plan for Hanuman).
            context: Additional context from the workflow state.

        Returns:
            An AgentResult with success/failure status, output, and
            optional error message.
        """
        ...
