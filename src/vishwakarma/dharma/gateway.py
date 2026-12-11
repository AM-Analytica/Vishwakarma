"""Dharma enforcement gateway.

Combines the side-effect-free evaluator with audit persistence.
The gateway calls the evaluator, then:
1. Writes audit event (ALLOW/DENY)
2. (Future: budget reservation, approval consumption, execution)
"""

from __future__ import annotations

from typing import Optional

from .evaluator import DharmaEvaluator
from .interfaces import (
    AuthorizationDecision,
    AuthorizationRequest,
    EnforcementGateway,
    PolicyContext,
)
from .audit import AuditLogger
from .exceptions import AuditError, AuditPersistenceError


class DharmaGateway:
    """Dharma enforcement gateway.

    Wraps the deterministic evaluator with audit persistence.
    Every authorization decision is recorded before returning.

    The gateway never calls the evaluator if the audit logger is
    corrupted or unavailable (fail-closed: audit persistence failure
    → DENY without evaluation).
    """

    def __init__(self, evaluator: DharmaEvaluator, audit_logger: AuditLogger):
        self._evaluator = evaluator
        self._audit = audit_logger

    def authorize(
        self, request: AuthorizationRequest, context: PolicyContext
    ) -> AuthorizationDecision:
        """Authorize a request, writing an audit event.

        If audit persistence fails, returns DENY without evaluating.
        If the audit chain is corrupted, returns DENY without evaluating.

        Returns:
            AuthorizationDecision (ALLOW or DENY with reason).
        """
        # Fail-closed: if audit is corrupted, deny everything
        if self._audit.is_corrupted:
            return AuthorizationDecision.deny(
                reason_code="audit_corrupted",
                detail="Audit chain requires manual intervention",
                policy_version=self._evaluator.policy.policy_version,
            )

        # Evaluate (side-effect-free)
        decision = self._evaluator.evaluate(request, context)

        # Write audit event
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
                policy_version=self._evaluator.policy.policy_version,
            )
        except AuditError:
            return AuthorizationDecision.deny(
                reason_code="audit_error",
                detail="Audit system error",
                policy_version=self._evaluator.policy.policy_version,
            )

        return decision