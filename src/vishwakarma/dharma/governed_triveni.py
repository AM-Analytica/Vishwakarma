"""Governed Triveni integration and credential isolation.

Wraps EmbeddedTriveni with Dharma authorization enforcement.
Agents call the governed gateway, which:
1. Checks Dharma policy (is this agent allowed to use this profile?)
2. Checks budget (has this task exceeded its limit?)
3. Calls EmbeddedTriveni.complete() (which resolves credentials internally)
4. Records audit event
5. Returns the LLMResponse to the agent

The agent never sees OPENROUTER_API_KEY. Triveni resolves it
internally. Dharma authorizes the agent's right to use the gateway.

Upstream provider credentials remain inside the trusted Triveni
boundary at all times.
"""

from __future__ import annotations

import threading
from typing import Optional, Callable
from datetime import datetime, timezone

from .interfaces import (
    AuthorizationDecision,
    AuthorizationRequest,
    PolicyContext,
    BudgetEnforcer,
    BudgetReservation,
)
from ..triveni.interfaces import LLMGateway, LLMMessage, LLMResponse, LLMRequestContext
from .evaluator import DharmaEvaluator
from .audit import AuditLogger
from .exceptions import AuditError, AuditPersistenceError


class GovernedTriveniGateway:
    """LLM gateway wrapper with Dharma authorization enforcement.

    Wraps EmbeddedTriveni (or any LLMGateway) with policy checks,
    budget enforcement, and audit logging. Agents call this wrapper
    instead of the raw Triveni gateway.

    The agent never sees provider credentials — they are resolved
    by EmbeddedTriveni internally. Dharma authorizes access.
    """

    def __init__(
        self,
        gateway: LLMGateway,
        evaluator: DharmaEvaluator,
        audit_logger: AuditLogger,
        *,
        agent_id: str = "",
        task_id: str = "",
        repository_id: str = "",
        budget_enforcer: Optional[BudgetEnforcer] = None,
        approval_validator: Optional[Callable] = None,
    ):
        self._gateway = gateway
        self._evaluator = evaluator
        self._audit = audit_logger
        self._agent_id = agent_id
        self._task_id = task_id
        self._repository_id = repository_id
        self._budget_enforcer = budget_enforcer
        self._approval_validator = approval_validator
        self._lock = threading.Lock()
        self._active_reservation: Optional[BudgetReservation] = None

    def complete(
        self,
        profile: str,
        messages: list[LLMMessage],
        context: Optional[LLMRequestContext] = None,
    ) -> LLMResponse:
        """Complete an LLM request with authorization enforcement.

        1. Build AuthorizationRequest
        2. Evaluate policy (side-effect-free)
        3. If ALLOW: check budget, reserve, call gateway, reconcile
        4. Write audit event
        5. Return response

        Raises:
            AuthorizationError: If the request is denied.
            Exception: On gateway failure (with cleanup).
        """
        policy_version = self._evaluator.policy.policy_version

        # 1. Build authorization request
        auth_request = AuthorizationRequest(
            action="llm.inference",
            agent_id=self._agent_id,
            profile=profile,
            resource="llm_profile",
            task_id=self._task_id,
        )

        policy_context = PolicyContext(
            repository_id=self._repository_id,
            task_id=self._task_id,
        )

        # 2. Evaluate policy
        decision = self._evaluator.evaluate(auth_request, policy_context)

        if not decision.allowed:
            self._audit_deny(auth_request, decision)
            from .exceptions import DharmaError
            raise DharmaError(f"Authorization denied: {decision.reason_code}")

        # 3. Budget enforcement
        reservation: Optional[BudgetReservation] = None
        if self._budget_enforcer:
            agent_def = self._evaluator.policy.agents.get(self._agent_id)
            if agent_def and (agent_def.max_tokens_per_task is not None
                              or agent_def.max_cost_microdollars is not None):
                try:
                    reservation = self._budget_enforcer.reserve(
                        agent_id=self._agent_id,
                        task_id=self._task_id,
                        estimated_max_tokens=agent_def.max_tokens_per_task or 0,
                        estimated_max_cost_microdollars=agent_def.max_cost_microdollars or 0,
                    )
                    self._active_reservation = reservation
                except Exception:
                    self._audit_deny(auth_request, AuthorizationDecision.deny(
                        reason_code="budget_reservation_error",
                        policy_version=policy_version,
                    ))
                    raise DharmaError("Budget reservation failed")

                if reservation is None:
                    self._audit_deny(auth_request, AuthorizationDecision.deny(
                        reason_code="budget_insufficient",
                        policy_version=policy_version,
                    ))
                    raise DharmaError("Budget insufficient")

        # 4. Call gateway
        try:
            response = self._gateway.complete(profile, messages, context)
        except Exception as e:
            # Clean up budget reservation on gateway failure
            if reservation and self._budget_enforcer:
                try:
                    self._budget_enforcer.reconcile(reservation, 0, 0)
                except Exception:
                    pass  # Best-effort cleanup
            self._active_reservation = None
            self._audit_error(auth_request, str(type(e).__name__))
            raise

        # 5. Reconcile budget
        if reservation and self._budget_enforcer:
            actual_tokens = response.total_tokens or 0
            actual_cost = response.estimated_cost or 0
            # Convert cost to microdollars if it's in dollars
            if isinstance(actual_cost, float):
                actual_cost = int(actual_cost * 1_000_000)
            try:
                self._budget_enforcer.reconcile(reservation, actual_tokens, actual_cost)
            except Exception:
                pass  # Best-effort
            self._active_reservation = None

        # 6. Audit
        self._audit_allow(auth_request, decision, response)

        return response

    def _audit_allow(self, request: AuthorizationRequest, decision: AuthorizationDecision,
                     response: LLMResponse) -> None:
        """Write an ALLOW audit event."""
        try:
            self._audit.create_and_log(
                agent_id=request.agent_id,
                action=request.action,
                decision="allow",
                decision_reason=decision.reason_code,
                action_target=f"profile={request.profile}",
                policy_version=decision.policy_version,
                matched_rule=decision.matched_rule,
                task_id=request.task_id,
                budget_before={
                    "input_tokens": response.input_tokens,
                    "output_tokens": response.output_tokens,
                    "total_tokens": response.total_tokens,
                    "estimated_cost": response.estimated_cost,
                },
            )
        except (AuditPersistenceError, AuditError):
            pass  # Best-effort — don't fail the LLM call

    def _audit_deny(self, request: AuthorizationRequest, decision: AuthorizationDecision) -> None:
        """Write a DENY audit event."""
        try:
            self._audit.create_and_log(
                agent_id=request.agent_id,
                action=request.action,
                decision="deny",
                decision_reason=decision.reason_code,
                action_target=f"profile={request.profile}",
                policy_version=decision.policy_version,
                task_id=request.task_id,
            )
        except (AuditPersistenceError, AuditError):
            pass

    def _audit_error(self, request: AuthorizationRequest, error_type: str) -> None:
        """Write an error audit event."""
        try:
            self._audit.create_and_log(
                agent_id=request.agent_id,
                action=request.action,
                decision="error",
                decision_reason=error_type,
                action_target=f"profile={request.profile}",
                task_id=request.task_id,
            )
        except (AuditPersistenceError, AuditError):
            pass