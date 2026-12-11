"""Typed exceptions for Dharma governance control plane.

All exceptions sanitize internal details. No credentials, API keys,
or provider-specific information leak through exception messages.
"""

from typing import Optional


class DharmaError(Exception):
    """Base error for all Dharma governance failures."""


class PolicyLoadError(DharmaError):
    """Raised when a policy file cannot be loaded or parsed."""

    def __init__(self, message: str, *, path: Optional[str] = None):
        super().__init__(message)
        self.path = path


class PolicyValidationError(DharmaError):
    """Raised when a loaded policy fails strict validation."""

    def __init__(self, message: str, *, field: Optional[str] = None):
        super().__init__(message)
        self.field = field


class UnknownActionError(DharmaError):
    """Raised when an action is not in the registry."""
    pass


class UnknownAgentError(DharmaError):
    """Raised when an agent is not in the policy."""
    pass


class UnknownResourceError(DharmaError):
    """Raised when a resource type is not in the policy."""
    pass


class AuthorizationDenial(Exception):
    """Raised internally when a request is denied.

    This is NOT a DharmaError — it is a control-flow signal for the
    evaluator. The gateway catches it and converts it to a DENY
    AuthorizationDecision with the reason code.
    """

    def __init__(self, reason_code: str, detail: str = ""):
        super().__init__(f"{reason_code}: {detail}" if detail else reason_code)
        self.reason_code = reason_code
        self.detail = detail


class AuditError(DharmaError):
    """Base error for audit subsystem failures."""
    pass


class AuditPersistenceError(AuditError):
    """Raised when audit persistence fails (fsync, write error)."""
    pass


class BudgetError(DharmaError):
    """Raised when budget reservation or reconciliation fails."""
    pass


class ApprovalError(DharmaError):
    """Raised when approval evidence is invalid, expired, or revoked."""
    pass