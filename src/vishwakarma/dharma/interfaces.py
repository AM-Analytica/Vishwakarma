"""Provider-independent interfaces for Dharma governance control plane.

These protocols define the public contracts that agents, enforcement
points, and trusted platform components interact with. Implementations
must be deterministic and fail-closed.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal
from typing import Protocol, runtime_checkable, Any, Optional


# ─── Authorization Request ─────────────────────────────────────


@dataclass(frozen=True)
class AuthorizationRequest:
    """A request for authorization to perform an action.

    Attributes:
        action: The registered action name (e.g., 'llm.inference').
        agent_id: The identity of the requesting agent.
        resource: Optional resource name (e.g., 'llm_profile').
        resource_path: Optional filesystem path (for file operations).
        profile: Optional LLM profile name (for llm.inference).
        command: Optional command string (for code.execute).
        task_id: Optional task identifier.
        workflow_id: Optional workflow identifier.
        correlation_id: Optional correlation identifier.
        remote: Optional git remote name (for git.push).
        ref: Optional git ref (for git.push).
        approval_evidence: Optional trusted approval evidence object.
        extra: Optional dict of additional attributes.
    """

    action: str
    agent_id: str
    resource: Optional[str] = None
    resource_path: Optional[str] = None
    profile: Optional[str] = None
    command: Optional[str] = None
    task_id: Optional[str] = None
    workflow_id: Optional[str] = None
    correlation_id: Optional[str] = None
    remote: Optional[str] = None
    ref: Optional[str] = None
    approval_evidence: Optional[ApprovalEvidence] = None
    extra: dict[str, Any] = field(default_factory=dict)
    sandbox_id: Optional[str] = None

    def is_well_formed(self) -> bool:
        """Check that the request has minimum required fields."""
        if not self.action or not isinstance(self.action, str):
            return False
        if not self.agent_id or not isinstance(self.agent_id, str):
            return False
        return True

    def canonical_digest(self) -> str:
        """Compute a SHA-256 digest of the canonical request representation."""
        payload = {
            "action": self.action,
            "agent_id": self.agent_id,
            "resource": self.resource,
            "resource_path": self.resource_path,
            "profile": self.profile,
            "command": self.command,
            "task_id": self.task_id,
            "workflow_id": self.workflow_id,
            "correlation_id": self.correlation_id,
            "remote": self.remote,
            "ref": self.ref,
        }
        if self.sandbox_id is not None:
            payload["sandbox_id"] = self.sandbox_id
        canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


# ─── Authorization Decision ────────────────────────────────────


@dataclass(frozen=True)
class AuthorizationDecision:
    """The result of evaluating an authorization request.

    Attributes:
        allowed: Whether the action is permitted.
        reason_code: Machine-readable reason (e.g., 'matched: ...' or 'unknown_action').
        detail: Human-readable detail.
        matched_rule: The policy rule that matched (for ALLOW), or None.
        policy_version: The policy version that produced this decision.
        timestamp: When the decision was made.
    """

    allowed: bool
    reason_code: str
    detail: str = ""
    matched_rule: Optional[str] = None
    policy_version: str = ""
    timestamp: str = field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )

    @classmethod
    def allow(cls, matched_rule: str, policy_version: str) -> AuthorizationDecision:
        return cls(
            allowed=True,
            reason_code=f"matched: {matched_rule}",
            matched_rule=matched_rule,
            policy_version=policy_version,
        )

    @classmethod
    def deny(cls, reason_code: str, detail: str = "", policy_version: str = "") -> AuthorizationDecision:
        return cls(
            allowed=False,
            reason_code=reason_code,
            detail=detail,
            policy_version=policy_version,
        )


# ─── Trusted Execution Context ─────────────────────────────────


@dataclass(frozen=True)
class PolicyContext:
    """Trusted policy context — NOT supplied by agents.

    Attributes:
        repository_id: Repository identity (Layer 3). None → fail closed.
        task_id: Task identity from trusted WorktreeManager.
        workspace_root: Trusted workspace root path (from WorktreeManager).
        repo_max_autonomy: Maximum autonomy level allowed by repository policy.
        vishwakarma_root: Vishwakarma project root path.
    """

    repository_id: Optional[str] = None
    task_id: Optional[str] = None
    workspace_root: Optional[str] = None
    repo_max_autonomy: Optional[int] = None
    vishwakarma_root: Optional[str] = None
    sandbox_id: Optional[str] = None
    sandbox_agent: Optional[str] = None
    sandbox_actions: frozenset[str] = field(default_factory=frozenset)

    def has_repository_identity(self) -> bool:
        return self.repository_id is not None and self.repository_id != ""

    def has_task_context(self) -> bool:
        return self.task_id is not None and self.task_id != ""


@dataclass(frozen=True)
class TrustedExecutionContext:
    """Full trusted context for policy evaluation.

    Combines PolicyContext with task capability information.
    All fields are trusted — never populated from agent-supplied values.
    """

    policy_context: PolicyContext
    task_max_autonomy: int = 0
    task_permitted_actions: frozenset[str] = field(default_factory=frozenset)
    task_denied_actions: frozenset[str] = field(default_factory=frozenset)


# ─── Approval Evidence ─────────────────────────────────────────


@dataclass(frozen=True)
class ApprovalEvidence:
    """Trusted approval evidence for a specific operation.

    M4.1 defines the contract and fail-closed behavior.
    M4.2 implements trusted issuance, validation, and lifecycle.

    Attributes:
        agent_id: Agent requesting the action.
        task_id: Task the action belongs to.
        repository_id: Repository identity.
        action: Exact action being approved.
        resource: Exact resource being approved, or None.
        operation_digest: SHA-256 hash of canonical request.
        approved_by: Human identity (OS user for local).
        approved_at: Timestamp of approval.
        expires_at: Expiration timestamp (replay prevention).
        consumed: Whether this approval has been used.
        revoked: Whether this approval has been revoked.
    """

    agent_id: str
    task_id: str
    repository_id: str
    action: str
    resource: Optional[str]
    operation_digest: str
    approved_by: str
    approved_at: str
    expires_at: str
    consumed: bool = False
    revoked: bool = False

    def is_expired(self, now: Optional[datetime] = None) -> bool:
        """Check if the approval has expired."""
        if now is None:
            now = datetime.now(timezone.utc)
        try:
            exp = datetime.fromisoformat(self.expires_at)
            return now >= exp
        except (ValueError, TypeError):
            return True  # Unparseable expiry → expired (fail closed)

    def is_valid(self, now: Optional[datetime] = None) -> bool:
        """Approval is valid if not expired, not consumed, not revoked."""
        if self.consumed:
            return False
        if self.revoked:
            return False
        if self.is_expired(now):
            return False
        return True


# ─── Budget ─────────────────────────────────────────────────────


@dataclass(frozen=True)
class BudgetReservation:
    """Budget reservation for a single operation.

    All monetary values use Decimal (fixed-precision) to avoid
    floating-point ambiguity. Microdollars (1/1,000,000 USD) are
    the smallest unit.

    Attributes:
        agent_id: Agent reserving budget.
        task_id: Task the reservation belongs to.
        reserved_tokens: Max tokens this request may consume.
        reserved_cost_microdollars: Max cost in microdollars.
        remaining_tokens: Remaining after this reservation.
        remaining_cost_microdollars: Remaining cost in microdollars.
        expires_at: Reservation TTL (ISO timestamp).
    """

    agent_id: str
    task_id: str
    reserved_tokens: int
    reserved_cost_microdollars: int
    remaining_tokens: int
    remaining_cost_microdollars: int
    expires_at: str


class BudgetEnforcer(Protocol):
    """Budget reservation and reconciliation interface.

    M4.1 defines the interface. Full runtime integration with
    Triveni is later milestone approval.
    """

    def reserve(
        self,
        agent_id: str,
        task_id: str,
        estimated_max_tokens: int,
        estimated_max_cost_microdollars: int,
    ) -> Optional[BudgetReservation]:
        """Reserve budget before execution. Returns None if insufficient."""
        ...

    def reconcile(
        self,
        reservation: BudgetReservation,
        actual_tokens: int,
        actual_cost_microdollars: int,
    ) -> None:
        """Reconcile actual usage against reservation after execution."""
        ...

    def remaining(
        self, agent_id: str, task_id: str
    ) -> tuple[int, int]:
        """Return (remaining_tokens, remaining_cost_microdollars)."""
        ...


# ─── Policy Evaluator Protocol ──────────────────────────────────


@runtime_checkable
class PolicyEvaluator(Protocol):
    """Provider-independent policy evaluation interface.

    Implementations must be deterministic: same input → same output.
    Must fail closed on any error (return DENY, never raise).
    The evaluator must be side-effect-free — no audit writes, no
    budget reservations, no approval consumption.
    """

    def evaluate(
        self, request: AuthorizationRequest, context: PolicyContext
    ) -> AuthorizationDecision:
        """Evaluate an authorization request deterministically.

        Args:
            request: The authorization request with agent identity,
                action, resource, and context.
            context: Trusted policy context (NOT agent-supplied).

        Returns:
            AuthorizationDecision with allow/deny and reason.
            Never raises — errors are returned as DENY.
        """
        ...


# ─── Enforcement Gateway ──────────────────────────────────────


class EnforcementGateway(Protocol):
    """Enforcement point that combines evaluation with side effects.

    The gateway calls the evaluator (side-effect-free), then:
    1. Reserves budget
    2. Writes audit event (ALLOW/DENY)
    3. Executes the action (if ALLOW)
    4. Reconciles budget
    5. Writes audit event (EXECUTED)
    6. Consumes approval evidence

    Agents call the gateway, not the evaluator directly.
    """

    def authorize(
        self, request: AuthorizationRequest, context: PolicyContext
    ) -> AuthorizationDecision:
        """Authorize a request, writing audit and reserving budget.

        Returns the authorization decision. Even on DENY, an audit
        event is written.
        """
        ...
