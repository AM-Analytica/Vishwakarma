"""M4.2 targeted security correction tests.

Tests the corrected mandatory audit enforcement, budget lifecycle,
and governed execution path.
"""

import os
import threading
import pytest
from datetime import datetime, timezone, timedelta
from unittest.mock import MagicMock, patch

from vishwakarma.dharma.audit import AuditLogger, AuditVerifier
from vishwakarma.dharma.evaluator import DharmaEvaluator
from vishwakarma.dharma.governed_triveni import GovernedTriveniGateway
from vishwakarma.dharma.interfaces import (
    AuthorizationRequest, AuthorizationDecision, PolicyContext,
    BudgetReservation,
)
from vishwakarma.dharma.loader import PolicyLoader
from vishwakarma.dharma.exceptions import DharmaError, AuditPersistenceError
from vishwakarma.triveni.interfaces import LLMGateway, LLMMessage, LLMResponse


@pytest.fixture
def policy():
    loader = PolicyLoader()
    path = os.path.join(
        os.path.dirname(__file__), "..", "config", "dharma-policy.yaml"
    )
    return loader.load(path)


@pytest.fixture
def evaluator(policy):
    return DharmaEvaluator(policy)


def _make_response(content="test", tokens=100, cost=0.001):
    return LLMResponse(
        content=content, profile="architect", model="test-model",
        input_tokens=tokens // 2, output_tokens=tokens // 2,
        total_tokens=tokens, estimated_cost=cost,
    )


def _always_succeed_budget():
    class Succeed:
        def __init__(self):
            self.reserved = False
            self.reconciled = False
            self.cancelled = False
        def reserve(self, agent_id, task_id, estimated_max_tokens, estimated_max_cost_microdollars):
            self.reserved = True
            return BudgetReservation(
                agent_id=agent_id, task_id=task_id,
                reserved_tokens=estimated_max_tokens,
                reserved_cost_microdollars=estimated_max_cost_microdollars,
                remaining_tokens=estimated_max_tokens,
                remaining_cost_microdollars=estimated_max_cost_microdollars,
                expires_at="2026-12-11T12:00:00Z",
            )
        def reconcile(self, reservation, actual_tokens, actual_cost_microdollars):
            self.reconciled = True
            if actual_tokens == 0 and actual_cost_microdollars == 0:
                self.cancelled = True
        def remaining(self, agent_id, task_id):
            return (9999, 9999)
    return Succeed()


class TestMandatoryPreInvocationAudit:
    """Pre-invocation audit is mandatory and fail-closed."""

    def test_provider_not_called_when_pre_audit_fails(self, policy, tmp_path):
        """When pre-invocation audit fails, the provider is NOT called.
        Verified using a provider spy that records whether it was called."""
        evaluator = DharmaEvaluator(policy)
        audit = AuditLogger(str(tmp_path / "audit.log"))

        # Spy: records whether complete() was called
        provider_called = threading.Event()
        mock_provider = MagicMock()
        def spy_complete(*args, **kwargs):
            provider_called.set()
            return _make_response()
        mock_provider.complete.side_effect = spy_complete

        budget = _always_succeed_budget()
        governed = GovernedTriveniGateway(
            gateway=mock_provider, evaluator=evaluator, audit_logger=audit,
            agent_id="maya", task_id="task-1",
            repository_id="AM-Analytica/Vishwakarma",
            budget_enforcer=budget,
        )

        # Make the first audit call (pre-invocation) fail
        original_create = audit.create_and_log
        call_count = [0]
        def failing_audit(*args, **kwargs):
            call_count[0] += 1
            if call_count[0] == 1:  # First call = pre-invocation
                raise AuditPersistenceError("Simulated failure")
            return original_create(*args, **kwargs)
        audit.create_and_log = failing_audit

        with pytest.raises(DharmaError, match="Pre-invocation audit failed"):
            governed.complete("architect", [
                LLMMessage(role="user", content="test"),
            ])

        # Verify provider was NOT called
        assert not provider_called.is_set(), "Provider was called despite audit failure!"
        # Verify budget was cancelled
        assert budget.cancelled, "Budget was not cancelled on audit failure"
        audit.release()

    def test_corrupted_audit_blocks_provider(self, policy, tmp_path):
        """Corrupted audit chain blocks all provider calls."""
        evaluator = DharmaEvaluator(policy)
        audit = AuditLogger(str(tmp_path / "audit.log"))
        audit._corrupted = True

        provider_called = threading.Event()
        mock_provider = MagicMock()
        def spy_complete(*args, **kwargs):
            provider_called.set()
            return _make_response()
        mock_provider.complete.side_effect = spy_complete

        governed = GovernedTriveniGateway(
            gateway=mock_provider, evaluator=evaluator, audit_logger=audit,
            agent_id="maya", task_id="task-1",
            repository_id="AM-Analytica/Vishwakarma",
        )

        with pytest.raises(DharmaError, match="corrupted"):
            governed.complete("architect", [
                LLMMessage(role="user", content="test"),
            ])

        assert not provider_called.is_set()
        audit.release()


class TestMandatoryPostInvocationAudit:
    """Post-invocation audit is mandatory and fail-closed."""

    def test_post_audit_failure_blocks_success(self, policy, tmp_path):
        """When post-invocation audit fails, the result is not returned."""
        evaluator = DharmaEvaluator(policy)
        audit = AuditLogger(str(tmp_path / "audit.log"))

        mock_provider = MagicMock()
        mock_provider.complete.return_value = _make_response()

        governed = GovernedTriveniGateway(
            gateway=mock_provider, evaluator=evaluator, audit_logger=audit,
            agent_id="maya", task_id="task-1",
            repository_id="AM-Analytica/Vishwakarma",
        )

        # Make the second audit call (post-invocation) fail
        original_create = audit.create_and_log
        call_count = [0]
        def failing_post_audit(*args, **kwargs):
            call_count[0] += 1
            if call_count[0] == 2:  # Second call = post-invocation
                raise AuditPersistenceError("Simulated failure")
            return original_create(*args, **kwargs)
        audit.create_and_log = failing_post_audit

        with pytest.raises(DharmaError, match="Post-invocation audit failed"):
            governed.complete("architect", [
                LLMMessage(role="user", content="test"),
            ])

        # Provider WAS called (pre-invocation audit succeeded)
        mock_provider.complete.assert_called_once()
        audit.release()


class TestBudgetLifecycle:
    """Budget reservation lifecycle: atomic, cancel, reconcile, conservative."""

    def test_budget_cancelled_on_pre_audit_failure(self, policy, tmp_path):
        """Budget is cancelled (reconciled to 0) when pre-invocation audit fails."""
        evaluator = DharmaEvaluator(policy)
        audit = AuditLogger(str(tmp_path / "audit.log"))

        mock_provider = MagicMock()
        mock_provider.complete.return_value = _make_response()

        budget = _always_succeed_budget()
        governed = GovernedTriveniGateway(
            gateway=mock_provider, evaluator=evaluator, audit_logger=audit,
            agent_id="maya", task_id="task-1",
            repository_id="AM-Analytica/Vishwakarma",
            budget_enforcer=budget,
        )

        # Make pre-invocation audit fail
        original_create = audit.create_and_log
        call_count = [0]
        def failing_audit(*args, **kwargs):
            call_count[0] += 1
            if call_count[0] == 1:
                raise AuditPersistenceError("fail")
            return original_create(*args, **kwargs)
        audit.create_and_log = failing_audit

        with pytest.raises(DharmaError):
            governed.complete("architect", [LLMMessage(role="user", content="t")])

        assert budget.reserved
        assert budget.cancelled  # Reconciled to 0,0
        audit.release()

    def test_conservative_reconciliation_on_provider_failure(self, policy, tmp_path):
        """Provider failure uses conservative reconciliation (full reserved amount)."""
        evaluator = DharmaEvaluator(policy)
        audit = AuditLogger(str(tmp_path / "audit.log"))

        mock_provider = MagicMock()
        mock_provider.complete.side_effect = RuntimeError("Provider down")

        class ConservativeBudget:
            def __init__(self):
                self.reconciled_with = None
            def reserve(self, agent_id, task_id, estimated_max_tokens, estimated_max_cost_microdollars):
                return BudgetReservation(
                    agent_id=agent_id, task_id=task_id,
                    reserved_tokens=estimated_max_tokens,
                    reserved_cost_microdollars=estimated_max_cost_microdollars,
                    remaining_tokens=estimated_max_tokens,
                    remaining_cost_microdollars=estimated_max_cost_microdollars,
                    expires_at="2026-12-11T12:00:00Z",
                )
            def reconcile(self, reservation, actual_tokens, actual_cost_microdollars):
                self.reconciled_with = (actual_tokens, actual_cost_microdollars)
            def remaining(self, agent_id, task_id):
                return (9999, 9999)

        budget = ConservativeBudget()
        governed = GovernedTriveniGateway(
            gateway=mock_provider, evaluator=evaluator, audit_logger=audit,
            agent_id="maya", task_id="task-1",
            repository_id="AM-Analytica/Vishwakarma",
            budget_enforcer=budget,
        )

        with pytest.raises(RuntimeError):
            governed.complete("architect", [LLMMessage(role="user", content="t")])

        # Conservative: full reserved amount, NOT zero
        assert budget.reconciled_with is not None
        assert budget.reconciled_with[0] > 0  # Not zero tokens
        audit.release()

    def test_successful_reconciliation_uses_actual_usage(self, policy, tmp_path):
        """Successful provider call reconciles with actual token usage."""
        evaluator = DharmaEvaluator(policy)
        audit = AuditLogger(str(tmp_path / "audit.log"))

        mock_provider = MagicMock()
        mock_provider.complete.return_value = _make_response(tokens=300, cost=0.005)

        class TrackingBudget:
            def __init__(self):
                self.actual = None
            def reserve(self, agent_id, task_id, estimated_max_tokens, estimated_max_cost_microdollars):
                return BudgetReservation(
                    agent_id=agent_id, task_id=task_id,
                    reserved_tokens=estimated_max_tokens,
                    reserved_cost_microdollars=estimated_max_cost_microdollars,
                    remaining_tokens=estimated_max_tokens,
                    remaining_cost_microdollars=estimated_max_cost_microdollars,
                    expires_at="2026-12-11T12:00:00Z",
                )
            def reconcile(self, reservation, actual_tokens, actual_cost_microdollars):
                self.actual = (actual_tokens, actual_cost_microdollars)
            def remaining(self, agent_id, task_id):
                return (9999, 9999)

        budget = TrackingBudget()
        governed = GovernedTriveniGateway(
            gateway=mock_provider, evaluator=evaluator, audit_logger=audit,
            agent_id="maya", task_id="task-1",
            repository_id="AM-Analytica/Vishwakarma",
            budget_enforcer=budget,
        )

        result = governed.complete("architect", [LLMMessage(role="user", content="t")])
        assert budget.actual == (300, 5000)  # 300 tokens, $0.005 = 5000 microdollars
        audit.release()


class TestCredentialIsolationVerification:
    """Verify synthetic credentials are absent from all surfaces."""

    def test_credentials_absent_from_governed_gateway_source(self):
        """No credential references in governed gateway source code."""
        import inspect
        src = inspect.getsource(GovernedTriveniGateway)
        assert "OPENROUTER_API_KEY" not in src
        assert "os.environ" not in src
        assert "os.getenv" not in src

    def test_credentials_absent_from_audit_records(self, policy, tmp_path):
        """No credentials in persisted audit records."""
        evaluator = DharmaEvaluator(policy)
        audit = AuditLogger(str(tmp_path / "audit.log"))

        mock_provider = MagicMock()
        mock_provider.complete.return_value = _make_response()

        governed = GovernedTriveniGateway(
            gateway=mock_provider, evaluator=evaluator, audit_logger=audit,
            agent_id="maya", task_id="task-1",
            repository_id="AM-Analytica/Vishwakarma",
        )

        governed.complete("architect", [LLMMessage(role="user", content="test")])
        audit.release()

        with open(str(tmp_path / "audit.log"), "r") as f:
            raw = f.read()
        assert "sk-or" not in raw
        assert "OPENROUTER" not in raw
        assert "ghp_" not in raw

    def test_credentials_absent_from_capability_payloads(self):
        """Capability canonical payload contains no credentials."""
        from vishwakarma.dharma.capability import Capability, CapabilityIssuer
        from vishwakarma.dharma.identity import AgentIdentity, TaskIdentity

        issuer = CapabilityIssuer()
        agent = AgentIdentity(agent_id="maya", display_name="Maya", autonomy_level=0)
        task = TaskIdentity.create("maya", "repo", "/workspace")
        cap = issuer.issue(
            agent, task,
            permitted_actions=frozenset({"llm.inference"}),
            permitted_profiles=frozenset({"architect"}),
            permitted_resources=frozenset({"llm_profile"}),
        )

        payload = cap.canonical_payload()
        assert "sk-or" not in payload
        assert "OPENROUTER" not in payload
        assert "credential" not in payload.lower() or "permitted" not in payload.lower()


class TestEndToEndGovernedInference:
    """End-to-end governed inference test using a synthetic provider."""

    def test_full_governed_inference_path(self, policy, tmp_path):
        """End-to-end: identity -> policy -> budget -> pre-audit -> provider -> reconcile -> post-audit."""
        evaluator = DharmaEvaluator(policy)
        audit = AuditLogger(str(tmp_path / "audit.log"))

        # Synthetic provider (spy)
        mock_provider = MagicMock()
        mock_provider.complete.return_value = _make_response(tokens=200, cost=0.003)

        # Budget enforcer (tracks lifecycle)
        class E2EBudget:
            def __init__(self):
                self.events = []
            def reserve(self, agent_id, task_id, estimated_max_tokens, estimated_max_cost_microdollars):
                self.events.append(("reserve", estimated_max_tokens, estimated_max_cost_microdollars))
                return BudgetReservation(
                    agent_id=agent_id, task_id=task_id,
                    reserved_tokens=estimated_max_tokens,
                    reserved_cost_microdollars=estimated_max_cost_microdollars,
                    remaining_tokens=estimated_max_tokens,
                    remaining_cost_microdollars=estimated_max_cost_microdollars,
                    expires_at="2026-12-11T12:00:00Z",
                )
            def reconcile(self, reservation, actual_tokens, actual_cost_microdollars):
                self.events.append(("reconcile", actual_tokens, actual_cost_microdollars))
            def remaining(self, agent_id, task_id):
                return (9999, 9999)

        budget = E2EBudget()

        governed = GovernedTriveniGateway(
            gateway=mock_provider,
            evaluator=evaluator,
            audit_logger=audit,
            agent_id="maya",
            task_id="task-e2e-001",
            repository_id="AM-Analytica/Vishwakarma",
            budget_enforcer=budget,
        )

        # Execute the full governed inference path
        result = governed.complete(
            "architect",
            [LLMMessage(role="user", content="Design a calculator")],
        )

        # Verify: response returned
        assert result is not None
        assert result.content == "test"

        # Verify: provider was called exactly once
        mock_provider.complete.assert_called_once()

        # Verify: budget lifecycle
        assert len(budget.events) == 2  # reserve + reconcile
        assert budget.events[0][0] == "reserve"
        assert budget.events[1][0] == "reconcile"
        assert budget.events[1][1] == 200  # actual tokens
        assert budget.events[1][2] == 3000  # $0.003 = 3000 microdollars

        # Verify: audit chain has 2 events (pre-invocation allow + post-invocation executed)
        is_valid, reason = AuditVerifier.verify_file(str(tmp_path / "audit.log"))
        assert is_valid is True
        assert "2 events" in reason

        audit.release()