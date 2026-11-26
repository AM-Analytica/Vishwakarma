"""Workflow state schema for Vishwakarma.

The WorkflowState is the shared state that flows through the Brahma
orchestrator graph. Each node reads from and writes to this state.
"""

from typing import TypedDict


class WorkflowState(TypedDict):
    """In-memory workflow state for the Brahma orchestrator.

    Fields:
        requirement: The input requirement from the user.
        plan: Maya's implementation plan derived from the requirement.
        implementation: Hanuman's implementation result derived from the plan.
    """

    requirement: str
    plan: str
    implementation: str