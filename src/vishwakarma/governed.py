"""Governed Brahma — orchestrator with Dharma enforcement.

Wraps Brahma with trusted execution context establishment and
governed agent selection. In governed mode:

- LLM-backed Maya uses GovernedTriveniGateway (not raw Triveni)
- Legacy LLMMayaAgent (--maya llm) is rejected for governed execution
- Mock mode is preserved for development and testing
- Missing governance dependencies fail closed (no ungoverned fallback)

Brahma itself is unchanged — it continues to use AgentBackend protocol.
The governance layer wraps agent construction, not the orchestration logic.
"""

from __future__ import annotations

import os
import subprocess
from typing import Optional

from .agents.base import AgentBackend
from .agents.maya import MayaAgent
from .agents.hanuman import HanumanAgent
from .agents.functional_hanuman import FunctionalHanumanAgent
from .agents.triveni_maya import TriveniMayaAgent
from .graph import Brahma
from .triveni import EmbeddedTriveni, ProfileRegistry
from .dharma.evaluator import DharmaEvaluator
from .dharma.audit import AuditLogger
from .dharma.gateway import DharmaGateway
from .dharma.governed_triveni import GovernedTriveniGateway
from .dharma.identity import IdentityRegistry, AgentIdentity, RepositoryIdentity
from .dharma.capability import CapabilityIssuer
from .dharma.approval import ApprovalManager
from .dharma.exceptions import DharmaError
from .dharma.loader import PolicyLoader
from .dharma.interfaces import PolicyContext
from .dharma.governed_sandbox import GovernedSandbox
from .sandbox.docker_backend import DockerSandboxBackend
from .sandbox.models import SandboxConfig
from .workspace import WorktreeManager, Workspace
from .delivery import GhPullRequestClient, GitDeliveryService


class GovernedBrahma:
    """Governed Brahma — orchestrator with Dharma enforcement.

    Wraps Brahma with:
    1. Trusted identity establishment (agents cannot self-identify)
    2. Governed Triveni for LLM-backed Maya (not raw Triveni)
    3. Legacy LLMMayaAgent rejection in governed mode
    4. Mock preservation for development
    5. Fail-closed when governance dependencies are missing

    In governed mode, --maya llm raises DharmaError (no ungoverned fallback).
    --maya triveni uses GovernedTriveniGateway.
    --maya mock uses MayaAgent (no LLM, no governance needed).
    """

    def __init__(
        self,
        *,
        evaluator: Optional[DharmaEvaluator] = None,
        audit_logger: Optional[AuditLogger] = None,
        identity_registry: Optional[IdentityRegistry] = None,
        capability_issuer: Optional[CapabilityIssuer] = None,
        approval_manager: Optional[ApprovalManager] = None,
        policy_path: Optional[str] = None,
    ):
        """Initialize governed Brahma with Dharma dependencies.

        Args:
            evaluator: Dharma policy evaluator. If None, loaded from policy_path.
            audit_logger: Audit logger. If None, created in a temp directory.
            identity_registry: Identity registry. If None, created empty.
            capability_issuer: Capability issuer. If None, created with random secret.
            approval_manager: Approval manager. If None, created with random secret.
            policy_path: Path to dharma-policy.yaml. Defaults to config/dharma-policy.yaml.

        Raises:
            DharmaError: If governance dependencies cannot be established.
        """
        self._evaluator = evaluator
        self._audit = audit_logger
        self._identity_registry = identity_registry or IdentityRegistry()
        self._capability_issuer = capability_issuer or CapabilityIssuer()
        self._approval_manager = approval_manager or ApprovalManager()
        self._policy_path = policy_path

        # Lazy-load evaluator and audit if not provided
        if self._evaluator is None:
            path = policy_path or os.path.join(
                os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                "config", "dharma-policy.yaml",
            )
            if not os.path.exists(path):
                raise DharmaError(f"Dharma policy not found: {path}")
            self._evaluator = DharmaEvaluator(PolicyLoader().load(path))

        if self._audit is None:
            import tempfile
            audit_dir = os.path.join(tempfile.gettempdir(), "vishwakarma-dharma")
            os.makedirs(audit_dir, exist_ok=True)
            self._audit = AuditLogger(os.path.join(audit_dir, "audit.log"))

    def create_orchestrator(
        self,
        requirement: str,
        *,
        maya_mode: str = "mock",
        agent_id: str = "maya",
        task_id: Optional[str] = None,
        repository_id: str = "",
        workspace_root: str = "",
        hanuman_mode: str = "mock",
        target_repo: Optional[str] = None,
        approval_provider=None,
        veda=None,
        session_id: Optional[str] = None,
    ) -> Brahma:
        """Create a governed Brahma orchestrator.

        Args:
            requirement: The requirement string.
            maya_mode: "mock", "triveni", or "llm".
                - "mock": Mock Maya (no LLM, no governance needed)
                - "triveni": Governed Triveni Maya (MANDATORY governance)
                - "llm": LEGACY direct-provider (REJECTED in governed mode)
            agent_id: Agent identity for the design agent.
            task_id: Task identity. If None, created via identity registry.
            repository_id: Repository identity for policy context.
            workspace_root: Trusted workspace root path.

        Returns:
            Brahma orchestrator with governed agents.

        Raises:
            DharmaError: If maya_mode is "llm" (legacy bypass rejected).
        """
        # REJECT legacy direct-provider in governed mode
        if maya_mode == "llm":
            raise DharmaError(
                "Legacy direct-provider mode (--maya llm) is not permitted in "
                "governed execution. Use --maya triveni for governed LLM "
                "inference or --maya mock for development."
            )

        # Mock mode — no LLM, no governance needed
        coding_agent, delivery_service = self._create_hanuman(
            hanuman_mode=hanuman_mode,
            target_repo=target_repo,
            approval_provider=approval_provider,
        )

        if maya_mode == "mock":
            design_agent: AgentBackend = MayaAgent()
            return Brahma(design_agent=design_agent, coding_agent=coding_agent, delivery_service=delivery_service, veda=veda, session_id=session_id)

        # Governed Triveni mode — MANDATORY governance
        if maya_mode == "triveni":
            # Establish trusted execution context
            if not repository_id:
                raise DharmaError("Governed execution requires repository identity")

            # Create or get agent identity
            agent_identity = self._identity_registry.get_agent(agent_id)
            if agent_identity is None:
                raise DharmaError(f"Agent {agent_id} not registered in identity registry")

            # Create task identity
            if task_id is None:
                task_identity = self._identity_registry.create_task(
                    agent_id=agent_id,
                    repository_id=repository_id,
                    workspace_root=workspace_root,
                )
            else:
                task_identity = self._identity_registry.get_task(task_id)
                if task_identity is None:
                    raise DharmaError(f"Task {task_id} not found in identity registry")

            # Build governed Triveni gateway
            raw_triveni = EmbeddedTriveni(profile_registry=ProfileRegistry())
            governed_gateway = GovernedTriveniGateway(
                gateway=raw_triveni,
                evaluator=self._evaluator,
                audit_logger=self._audit,
                agent_id=agent_id,
                task_id=task_identity.task_id,
                repository_id=repository_id,
            )

            design_agent = TriveniMayaAgent(
                gateway=governed_gateway,
                profile="architect",
            )

            return Brahma(design_agent=design_agent, coding_agent=coding_agent, delivery_service=delivery_service, veda=veda, session_id=session_id)

        raise DharmaError(f"Unknown maya mode: {maya_mode}")

    def _create_hanuman(self, *, hanuman_mode: str, target_repo: Optional[str], approval_provider):
        if hanuman_mode == "mock":
            return HanumanAgent(), None
        if hanuman_mode != "functional" or not target_repo:
            raise DharmaError("Functional Hanuman requires an existing --target-repo")

        manager = WorktreeManager(target_repo)
        backend = DockerSandboxBackend()
        raw_gateway = EmbeddedTriveni(profile_registry=ProfileRegistry())
        repository_id = str(__import__("pathlib").Path(target_repo).resolve())
        if self._identity_registry.get_agent("hanuman") is None:
            self._identity_registry.register_agent(AgentIdentity("hanuman", autonomy_level=1))
        self._identity_registry.register_repository(RepositoryIdentity(repository_id))
        services: dict[str, tuple] = {}

        if approval_provider is None:
            def approval_provider(_session, request):
                task = self._identity_registry.get_task(request.task_id)
                if task is None:
                    return None
                print("Generated artifacts are ready for review:")
                print(f"  approval digest: {request.correlation_id}")
                answer = input("Authorize publication to the managed worktree? [y/N] ").strip().lower()
                if answer not in {"y", "yes"}:
                    return None
                pending = self._approval_manager.request_approval(
                    request.agent_id, request.task_id, task.repository_id,
                    request.action, request.resource, request.canonical_digest(),
                )
                return self._approval_manager.approve(pending.request_id, "human-cli")

        def gateway_factory(workspace: Workspace):
            task = self._identity_registry.create_task(
                agent_id="hanuman", repository_id=repository_id,
                workspace_root=workspace.path,
            )
            governed_gateway = GovernedTriveniGateway(
                gateway=raw_gateway, evaluator=self._evaluator,
                audit_logger=self._audit, agent_id="hanuman",
                task_id=task.task_id, repository_id=repository_id,
            )
            services[workspace.path] = (task, governed_gateway)
            return governed_gateway

        def session_factory(workspace: Workspace):
            task, _ = services[workspace.path]
            capability = self._capability_issuer.issue(
                self._identity_registry.get_agent("hanuman"), task,
                frozenset({
                    "sandbox.create", "sandbox.transfer", "sandbox.execute",
                    "sandbox.inspect", "sandbox.cancel", "sandbox.apply",
                    "code.execute", "file.write",
                }), frozenset({"coding"}), frozenset({"worktree"}),
            )
            policy_gateway = DharmaGateway(
                self._evaluator, self._audit,
                approval_validator=self._approval_manager.validate_evidence,
                approval_consumer=self._approval_manager.consume,
            )
            return GovernedSandbox(
                gateway=policy_gateway, backend=backend,
                identities=self._identity_registry,
                issuer=self._capability_issuer, capability=capability,
                manager=manager,
                config=SandboxConfig("conservative", "python:3.12-slim", task.task_id),
            )

        agent = FunctionalHanumanAgent(
            gateway=None, gateway_factory=gateway_factory,
            worktree_manager=manager, session_factory=session_factory,
            approval_provider=approval_provider,
        )
        delivery_gateway = DharmaGateway(self._evaluator, self._audit)
        remote_url = subprocess.run(["git", "config", "--get", "remote.origin.url"], cwd=target_repo, capture_output=True, text=True, timeout=10).stdout.strip()
        repository = None
        if "github.com/" in remote_url:
            repository = remote_url.removesuffix(".git").split("github.com/")[-1]
        elif "github.com:" in remote_url:
            repository = remote_url.removesuffix(".git").split("github.com:")[-1]
        delivery = GitDeliveryService(
            gateway=delivery_gateway,
            context=PolicyContext(repository_id=repository_id),
            pr_client=GhPullRequestClient(repository=repository),
        )
        return agent, delivery

    def get_policy_context(
        self,
        repository_id: str = "",
        task_id: str = "",
        workspace_root: str = "",
    ) -> PolicyContext:
        """Build a PolicyContext for Dharma evaluation."""
        return PolicyContext(
            repository_id=repository_id,
            task_id=task_id,
            workspace_root=workspace_root,
        )
