"""Dharma — deterministic governance control plane for Vishwakarma.

Dharma is a deterministic platform service, not an LLM-powered agent.
It enforces authorization policies at execution boundaries, produces
structured tamper-evident audit logs, and supports human approval
workflows. It is default-deny and fail-closed on all error paths.

Dharma is NOT a security sandbox. It makes policy decisions; the OS
provides isolation boundaries (M4.3).

Components:
    - Policy schema models and strict loader
    - Canonical action registry
    - Immutable policy snapshots
    - Provider-independent PolicyEvaluator protocol
    - Deterministic native Python evaluator
    - Four-layer policy intersection
    - Effective autonomy evaluation
    - Canonical resource resolution
    - Authorization request and decision contracts
    - Enforcement gateway abstraction
    - Approval evidence interface
    - Budget authorization and reservation interfaces
    - Structured audit events
    - Durable single-writer audit persistence
    - Hash-chain verification
    - Restart and partial-write recovery
    - Credential redaction
    - Fail-closed error handling
"""

from .interfaces import (
    PolicyEvaluator,
    AuthorizationRequest,
    AuthorizationDecision,
    PolicyContext,
    TrustedExecutionContext,
    ApprovalEvidence,
    BudgetReservation,
    BudgetEnforcer,
    EnforcementGateway,
)
from .models import (
    ActionDefinition,
    ResourceDefinition,
    AgentDefinition,
    AutonomyLevelDefinition,
    AutonomyRestriction,
    PolicySnapshot,
    CapabilityEntry,
)
from .exceptions import (
    DharmaError,
    PolicyLoadError,
    PolicyValidationError,
    UnknownActionError,
    UnknownAgentError,
    UnknownResourceError,
    AuthorizationDenial,
    AuditError,
    AuditPersistenceError,
    BudgetError,
    ApprovalError,
)
from .loader import PolicyLoader
from .evaluator import DharmaEvaluator
from .audit import AuditLogger, AuditEvent, AuditVerifier
from .gateway import DharmaGateway
from .identity import AgentIdentity, TaskIdentity, RepositoryIdentity, IdentityRegistry
from .capability import Capability, CapabilityIssuer
from .approval import ApprovalManager, ApprovalRequest
from .governed_triveni import GovernedTriveniGateway

__all__ = [
    # Interfaces
    "PolicyEvaluator",
    "AuthorizationRequest",
    "AuthorizationDecision",
    "PolicyContext",
    "TrustedExecutionContext",
    "ApprovalEvidence",
    "BudgetReservation",
    "BudgetEnforcer",
    "EnforcementGateway",
    # Models
    "ActionDefinition",
    "ResourceDefinition",
    "AgentDefinition",
    "AutonomyLevelDefinition",
    "AutonomyRestriction",
    "PolicySnapshot",
    "CapabilityEntry",
    # Exceptions
    "DharmaError",
    "PolicyLoadError",
    "PolicyValidationError",
    "UnknownActionError",
    "UnknownAgentError",
    "UnknownResourceError",
    "AuthorizationDenial",
    "AuditError",
    "AuditPersistenceError",
    "BudgetError",
    "ApprovalError",
    # M4.1 Implementation
    "PolicyLoader",
    "DharmaEvaluator",
    "AuditLogger",
    "AuditEvent",
    "AuditVerifier",
    "DharmaGateway",
    # M4.2 Implementation
    "AgentIdentity",
    "TaskIdentity",
    "RepositoryIdentity",
    "IdentityRegistry",
    "Capability",
    "CapabilityIssuer",
    "ApprovalManager",
    "ApprovalRequest",
    "GovernedTriveniGateway",
]