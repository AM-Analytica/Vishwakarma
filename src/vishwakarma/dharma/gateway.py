"""Dharma enforcement gateway.

Combines the side-effect-free evaluator with audit persistence,
approval validation, and budget enforcement.

The gateway calls the evaluator (side-effect-free), then:
1. Checks mandatory prerequisites (approval, budget)
2. Writes audit event (ALLOW/DENY)
3. (Future: budget reservation, approval consumption, execution)

A provisional policy ALLOW does NOT become executable authorization
when prerequisites fail. The gateway enforces all mandatory checks
before returning ALLOW.
"""

from __future__ import annotations

from typing import Optional, Callable

from .evaluator import DharmaEvaluator
from .interfaces import (
    AuthorizationDecision,
    AuthorizationRequest,
    BudgetEnforcer,
    BudgetReservation,
    EnforcementGateway,
    PolicyContext,
    ApprovalEvidence,
)
from .audit import AuditLogger
from .exceptions import AuditError, AuditPersistenceError


class DharmaGateway:
    """Dharma enforcement gateway.

    Wraps the deterministic evaluator with audit persistence,
    approval validation, and budget enforcement.

    The gateway never calls the evaluator if the audit logger is
    corrupted or unavailable (fail-closed: audit persistence failure
    → DENY without evaluation).

    A provisional policy ALLOW from the evaluator does NOT become
    executable authorization when:
    - Required approval evidence is absent or invalid
    - Trusted approval validation is unavailable
    - Required budget enforcement is unavailable or fails
    - Mandatory audit persistence fails
    """

    def __init__(
        self,
        evaluator: DharmaEvaluator,
        audit_logger: AuditLogger,
        *,
        approval_validator: Optional[Callable[[ApprovalEvidence], bool]] = None,
        approval_consumer: Optional[Callable[[ApprovalEvidence], bool]] = None,
        budget_enforcer: Optional[BudgetEnforcer] = None,
    ):
        self._evaluator = evaluator
        self._audit = audit_logger
        self._approval_validator = approval_validator
        self._approval_consumer = approval_consumer
        self._budget_enforcer = budget_enforcer

    def authorize(
        self, request: AuthorizationRequest, context: PolicyContext
    ) -> AuthorizationDecision:
        """Authorize a request, enforcing all mandatory prerequisites.

        Sequence:
        1. If audit is corrupted → DENY (no evaluation)
        2. Evaluate policy (side-effect-free) → provisional ALLOW/DENY
        3. If provisional ALLOW:
           a. If action requires approval:
              - If approval evidence is missing → DENY
              - If approval validator is unavailable → DENY
              - If validator rejects → DENY
              - If scope/digest mismatch → DENY
           b. If action requires budget (has budget config):
              - If budget enforcer is unavailable → DENY
              - If reservation fails → DENY
        4. Write audit event (with redaction, fsync)
        5. If audit persistence fails → DENY
        6. Return decision

        Returns:
            AuthorizationDecision (ALLOW or DENY with reason).
        """
        policy_version = self._evaluator.policy.policy_version

        # 1. Fail-closed: if audit is corrupted, deny everything
        if self._audit.is_corrupted:
            return AuthorizationDecision.deny(
                reason_code="audit_corrupted",
                detail="Audit chain requires manual intervention",
                policy_version=policy_version,
            )

        # 2. Evaluate (side-effect-free)
        decision = self._evaluator.evaluate(request, context)

        # 3. If provisional ALLOW, enforce mandatory prerequisites
        if decision.allowed:
            action_def = self._evaluator.policy.actions.get(request.action)

            # 3a. Approval prerequisite
            if action_def and action_def.requires_approval:
                ev = request.approval_evidence
                if ev is None:
                    decision = AuthorizationDecision.deny(
                        reason_code="approval_required",
                        detail="Approval evidence is required but not provided",
                        policy_version=policy_version,
                    )
                elif self._approval_validator is None:
                    decision = AuthorizationDecision.deny(
                        reason_code="approval_validator_unavailable",
                        detail="Trusted approval validation is unavailable",
                        policy_version=policy_version,
                    )
                elif not self._approval_validator(ev):
                    decision = AuthorizationDecision.deny(
                        reason_code="approval_validation_failed",
                        detail="Approval evidence was rejected by validator",
                        policy_version=policy_version,
                    )
                elif ev.agent_id != request.agent_id:
                    decision = AuthorizationDecision.deny(
                        reason_code="approval_agent_mismatch",
                        detail="Approval evidence agent_id does not match request",
                        policy_version=policy_version,
                    )
                elif ev.action != request.action:
                    decision = AuthorizationDecision.deny(
                        reason_code="approval_scope_mismatch",
                        detail="Approval evidence action does not match request",
                        policy_version=policy_version,
                    )
                elif ev.operation_digest != request.canonical_digest():
                    decision = AuthorizationDecision.deny(
                        reason_code="approval_digest_mismatch",
                        detail="Approval evidence digest does not match request",
                        policy_version=policy_version,
                    )

            if decision.allowed and request.action == "sandbox.apply":
                evidence = request.approval_evidence
                if (not action_def.requires_approval or evidence is None
                        or evidence.task_id != context.task_id
                        or evidence.repository_id != context.repository_id
                        or evidence.resource != request.resource
                        or evidence.is_expired() or evidence.revoked or evidence.consumed
                        or self._approval_consumer is None or not self._approval_consumer(evidence)):
                    decision = AuthorizationDecision.deny(
                        reason_code="artifact_approval_invalid", policy_version=policy_version,
                    )

            # 3b. Budget prerequisite
            if decision.allowed:
                agent_def = self._evaluator.policy.agents.get(request.agent_id)
                has_budget = (
                    agent_def is not None and (
                        agent_def.max_tokens_per_task is not None
                        or agent_def.max_cost_microdollars is not None
                    )
                )
                # Sandbox operations use backend resource admission, not LLM token reservations.
                bound_execution = (request.action in ("code.execute", "file.write") and request.sandbox_id
                                   and request.sandbox_id == context.sandbox_id
                                   and ("sandbox.execute" if request.action == "code.execute"
                                        else "sandbox.apply") in context.sandbox_actions)
                if has_budget and not request.action.startswith("sandbox.") and not bound_execution:
                    if self._budget_enforcer is None:
                        decision = AuthorizationDecision.deny(
                            reason_code="budget_enforcer_unavailable",
                            detail="Budget enforcement is required but unavailable",
                            policy_version=policy_version,
                        )
                    else:
                        reservation = self._budget_enforcer.reserve(
                            agent_id=request.agent_id,
                            task_id=request.task_id or "",
                            estimated_max_tokens=agent_def.max_tokens_per_task or 0,
                            estimated_max_cost_microdollars=agent_def.max_cost_microdollars or 0,
                        )
                        if reservation is None:
                            decision = AuthorizationDecision.deny(
                                reason_code="budget_insufficient",
                                detail="Budget reservation failed — insufficient remaining budget",
                                policy_version=policy_version,
                            )

        # 4. Write audit event (with redaction, fsync)
        try:
            self._audit.create_and_log(
                agent_id=request.agent_id,
                action=request.action,
                decision="allow" if decision.allowed else "deny",
                decision_reason=decision.reason_code,
                action_target=request.resource or request.resource_path or "",
                policy_version=decision.policy_version,
                matched_rule=decision.matched_rule,
                workflow_id=request.workflow_id,
                correlation_id=request.correlation_id,
                task_id=request.task_id,
            )
        except AuditPersistenceError:
            # Fail-closed: audit persistence failed → DENY
            return AuthorizationDecision.deny(
                reason_code="audit_persistence_failed",
                detail="Audit log could not be written",
                policy_version=policy_version,
            )
        except AuditError:
            return AuthorizationDecision.deny(
                reason_code="audit_error",
                detail="Audit system error",
                policy_version=policy_version,
            )

        return decision

    def record_outcome(self, request: AuthorizationRequest, outcome: str) -> None:
        """Persist a result without logging command arguments or artifact contents."""
        self._audit.create_and_log(
            agent_id=request.agent_id, action=request.action,
            decision="allow" if outcome == "completed" else "deny",
            decision_reason=outcome, action_target=request.sandbox_id or request.resource,
            task_id=request.task_id, workflow_id=request.workflow_id,
            correlation_id=request.correlation_id,
            policy_version=self._evaluator.policy.policy_version,
        )
