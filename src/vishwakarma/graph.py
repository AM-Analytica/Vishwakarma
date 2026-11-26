"""Brahma — the central LangGraph orchestrator.

In Hindu tradition, Brahma is the creator — he brings the workflow into
being and orchestrates its execution. Here, Brahma wires a simple sequential
LangGraph workflow: Maya (design) → Hanuman (coding) → Final State.

Agents are injected via dependency injection so mock agents can be replaced
with real implementations without changing the orchestration logic.
"""

from langgraph.graph import StateGraph, START, END

from .state import WorkflowState
from .agents.base import AgentBackend


class Brahma:
    """Brahma — the central orchestrator.

    Orchestrates a sequential workflow: Maya → Hanuman → Final State.
    Agent backends are injected at construction time.

    Args:
        design_agent: Agent that receives a requirement and returns a plan.
            Must satisfy the AgentBackend protocol.
        coding_agent: Agent that receives a plan and returns an implementation.
            Must satisfy the AgentBackend protocol.

    Example:
        >>> brahma = Brahma(design_agent=MayaAgent(), coding_agent=HanumanAgent())
        >>> result = brahma.run("Build a calculator")
        >>> result["plan"]       # Maya's plan
        >>> result["implementation"]  # Hanuman's implementation
    """

    def __init__(self, design_agent: AgentBackend, coding_agent: AgentBackend):
        self.design_agent = design_agent
        self.coding_agent = coding_agent
        self.graph = self._build_graph()

    def _maya_node(self, state: WorkflowState) -> dict:
        """Maya node — transforms requirement into implementation plan."""
        plan = self.design_agent.run(state["requirement"], dict(state))
        return {"plan": plan}

    def _hanuman_node(self, state: WorkflowState) -> dict:
        """Hanuman node — transforms plan into implementation result."""
        implementation = self.coding_agent.run(state["plan"], dict(state))
        return {"implementation": implementation}

    def _build_graph(self):
        """Build and compile the LangGraph workflow.

        Graph: START → maya → hanuman → END
        """
        builder = StateGraph(WorkflowState)
        builder.add_node("maya", self._maya_node)
        builder.add_node("hanuman", self._hanuman_node)
        builder.add_edge(START, "maya")
        builder.add_edge("maya", "hanuman")
        builder.add_edge("hanuman", END)
        return builder.compile()

    def run(self, requirement: str) -> WorkflowState:
        """Run a requirement through the Brahma orchestrator.

        Args:
            requirement: The input requirement string.

        Returns:
            The final WorkflowState with all fields populated.
        """
        return self.graph.invoke({"requirement": requirement})