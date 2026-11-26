"""Maya — the mock design agent.

In Hindu tradition, Maya is the power of manifestation — she shapes
the abstract into the concrete. Here, Maya receives a requirement
and returns a predefined implementation plan.
"""

from .base import AgentResult


class MayaAgent:
    """Maya — mock design agent.

    Receives a requirement string and returns a predefined implementation plan.
    Satisfies the AgentBackend protocol via structural subtyping.

    Replace with a real design agent by injecting any object with a
    `run(task: str, context: dict) -> AgentResult` method into Brahma.
    """

    def run(self, task: str, context: dict) -> AgentResult:
        """Transform a requirement into an implementation plan.

        Args:
            task: The requirement string from the user.
            context: The full workflow state as a dict.

        Returns:
            AgentResult with success=True and the plan as output.
        """
        plan = (
            f"Implementation Plan\n"
            f"===================\n"
            f"Requirement: {task}\n\n"
            f"1. Analyze requirements\n"
            f"2. Design component architecture\n"
            f"3. Define interfaces and data contracts\n"
            f"4. Plan implementation steps\n"
            f"5. Identify testing strategy"
        )
        return AgentResult(success=True, output=plan)