"""Brahma — the central LangGraph orchestrator.

In Hindu tradition, Brahma is the creator — he brings the workflow into
being and orchestrates its execution. Here, Brahma wires a simple sequential
LangGraph workflow: Maya (design) → Vishnu (coding) → Final State.

Agents are injected via dependency injection so mock agents can be replaced
with real implementations without changing the orchestration logic.
"""

from langgraph.graph import StateGraph, START, END

from .state import WorkflowState
from .agents.base import AgentBackend, AgentResult


class Brahma:
    """Brahma — the central orchestrator.

    Orchestrates a sequential workflow: Maya → Vishnu → Final State.
    If Maya fails, the workflow terminates without invoking Vishnu.
    If Vishnu fails, the workflow terminates with a failed status.
    Agent backends are injected at construction time.

    Args:
        design_agent: Agent that receives a requirement and returns a plan.
            Must satisfy the AgentBackend protocol.
        coding_agent: Agent that receives a plan and returns an implementation.
            Must satisfy the AgentBackend protocol.

    Raises:
        TypeError: If either agent does not satisfy the AgentBackend protocol.

    Example:
        >>> brahma = Brahma(design_agent=MayaAgent(), coding_agent=VishnuAgent())
        >>> result = brahma.run("Build a calculator")
        >>> result["status"]  # "completed" or "failed"
        >>> result["plan"]       # Maya's plan
        >>> result["implementation"]  # Vishnu's implementation
    """

    def __init__(self, design_agent: AgentBackend, coding_agent: AgentBackend, delivery_service=None, veda=None, session_id: str | None = None):
        if not isinstance(design_agent, AgentBackend):
            raise TypeError(
                f"design_agent must satisfy the AgentBackend protocol, "
                f"got {type(design_agent).__name__}"
            )
        if not isinstance(coding_agent, AgentBackend):
            raise TypeError(
                f"coding_agent must satisfy the AgentBackend protocol, "
                f"got {type(coding_agent).__name__}"
            )
        self.design_agent = design_agent
        self.coding_agent = coding_agent
        self.delivery_service = delivery_service
        self.veda = veda
        self.session_id = session_id
        self.graph = self._build_graph()

    def _maya_node(self, state: WorkflowState) -> dict:
        """Maya node — transforms requirement into implementation plan.

        On success, returns {"plan": plan}. On failure, returns
        {"plan": "", "status": "failed", "error": ..., "failed_agent": "maya"}.
        """
        try:
            result = self.design_agent.run(state["requirement"], dict(state))
            if result.success:
                return {"plan": result.output}
            return {
                "plan": "",
                "status": "failed",
                "error": result.error or "Maya agent failed without error message",
                "failed_agent": "maya",
            }
        except Exception as e:
            return {
                "plan": "",
                "status": "failed",
                "error": f"Maya raised {type(e).__name__}",
                "failed_agent": "maya",
            }

    def _vishnu_node(self, state: WorkflowState) -> dict:
        """Vishnu node — transforms plan into implementation result.

        On success, returns {"implementation": impl, "status": "completed"}.
        On failure, returns {"implementation": "", "status": "failed", ...}.
        """
        try:
            result = self.coding_agent.run(state["plan"], dict(state))
            if result.success:
                update = {"implementation": result.output, "status": "completed"}
                if result.metadata:
                    update.update({
                        key: value for key, value in result.metadata.items()
                        if key in {"artifacts", "test_results", "failure_details", "workspace", "branch", "target_repo", "delivery"}
                    })
                return update
            return {
                "implementation": "",
                "status": "failed",
                "error": result.error or "Vishnu agent failed without error message",
                "failed_agent": "vishnu",
                "failure_details": result.metadata.get("failure_details", ""),
            }
        except Exception as e:
            return {
                "implementation": "",
                "status": "failed",
                "error": f"Vishnu raised {type(e).__name__}",
                "failed_agent": "vishnu",
            }

    def _route_after_maya(self, state: WorkflowState) -> str:
        """Route after Maya: skip Vishnu if Maya failed."""
        if state.get("status") == "failed":
            return END
        return "vishnu"

    def _build_graph(self):
        """Build and compile the LangGraph workflow.

        Graph: START → maya → [conditional] → vishnu → END
        If Maya fails, the conditional edge routes directly to END,
        skipping Vishnu entirely.
        """
        builder = StateGraph(WorkflowState)
        builder.add_node("maya", self._maya_node)
        builder.add_node("vishnu", self._vishnu_node)
        builder.add_edge(START, "maya")
        builder.add_conditional_edges("maya", self._route_after_maya)
        builder.add_edge("vishnu", END)
        return builder.compile()

    def run(self, requirement: str) -> WorkflowState:
        """Run a requirement through the Brahma orchestrator.

        Args:
            requirement: The input requirement string. Must be a non-empty string.

        Returns:
            The final WorkflowState with all fields populated.
            Check result["status"] for "completed" or "failed".

        Raises:
            ValueError: If requirement is empty or not a string.
        """
        if not requirement or not isinstance(requirement, str):
            raise ValueError("requirement must be a non-empty string")
        history = self.veda.history(self.session_id) if self.veda and self.session_id else []
        result = self.graph.invoke({
            "requirement": requirement,
            "status": "running",
            "error": "",
            "failed_agent": "",
            "history": history,
        })
        if self.delivery_service is not None and result.get("status") == "completed":
            delivery = self.delivery_service.deliver_from_workflow(result)
            result = dict(result)
            result["delivery"] = delivery.__dict__ if hasattr(delivery, "__dict__") else delivery
            if not delivery.success:
                result["status"] = "failed"
                result["error"] = delivery.error
        if self.veda and self.session_id:
            self.veda.append_message(self.session_id, "user", requirement)
            self.veda.append_message(self.session_id, "assistant", result.get("implementation") or result.get("error", ""))
            delivery = result.get("delivery") or {}
            self.veda.record_task(
                self.session_id, requirement=requirement, status=result.get("status", "failed"),
                plan=result.get("plan", ""), implementation=result.get("implementation", ""),
                test_results=result.get("test_results", ""), pr_url=delivery.get("pr_url", ""),
            )
        return result
