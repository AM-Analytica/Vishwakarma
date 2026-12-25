"""Workflow state schema for Vishwakarma.

The WorkflowState is the shared state that flows through the Brahma
orchestrator graph. Each node reads from and writes to this state.
"""

from typing import NotRequired, TypedDict


class WorkflowState(TypedDict):
    """In-memory workflow state for the Brahma orchestrator.

    Fields:
        requirement: The input requirement from the user.
        plan: Maya's implementation plan derived from the requirement.
        implementation: Hanuman's implementation result derived from the plan.
        status: Workflow status — "running", "completed", or "failed".
        error: Human-readable error message. Empty string when no error.
        failed_agent: Name of the agent that failed ("maya" or "hanuman").
            Empty string when no agent has failed.
    """

    requirement: str
    plan: str
    implementation: str
    status: str
    error: str
    failed_agent: str
    artifacts: NotRequired[list[str]]
    test_results: NotRequired[str]
    failure_details: NotRequired[str]
    workspace: NotRequired[str]
    branch: NotRequired[str]
    target_repo: NotRequired[str]
    delivery: NotRequired[dict]
    history: NotRequired[list[dict[str, str]]]
