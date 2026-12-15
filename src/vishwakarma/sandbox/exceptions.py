"""Typed exceptions for the sandbox execution subsystem.

All exceptions sanitize internal details. No credentials, host paths,
or Docker daemon internals leak through exception messages.
"""

from __future__ import annotations

from typing import Optional


class SandboxError(Exception):
    """Base error for all sandbox execution failures."""


class SandboxCreationError(SandboxError):
    """Raised when a sandbox cannot be created."""

    def __init__(self, message: str, *, sandbox_id: Optional[str] = None):
        super().__init__(message)
        self.sandbox_id = sandbox_id


class SandboxExecutionError(SandboxError):
    """Raised when command execution fails (not timeout/cancellation)."""

    def __init__(self, message: str, *, sandbox_id: Optional[str] = None,
                 exit_code: Optional[int] = None):
        super().__init__(message)
        self.sandbox_id = sandbox_id
        self.exit_code = exit_code


class SandboxTimeoutError(SandboxError):
    """Raised when execution exceeds the timeout deadline."""

    def __init__(self, message: str, *, sandbox_id: Optional[str] = None,
                 timeout_seconds: Optional[float] = None):
        super().__init__(message)
        self.sandbox_id = sandbox_id
        self.timeout_seconds = timeout_seconds


class SandboxCancellationError(SandboxError):
    """Raised when execution is cancelled."""

    def __init__(self, message: str, *, sandbox_id: Optional[str] = None):
        super().__init__(message)
        self.sandbox_id = sandbox_id


class SandboxDestructionError(SandboxError):
    """Raised when sandbox destruction fails."""

    def __init__(self, message: str, *, sandbox_id: Optional[str] = None):
        super().__init__(message)
        self.sandbox_id = sandbox_id


class BackendUnavailableError(SandboxError):
    """Raised when the execution backend is not available.

    The sandbox must fail closed — no automatic fallback to a weaker
    execution backend.
    """


class ConfigurationValidationError(SandboxError):
    """Raised when a sandbox or execution configuration is invalid.

    This includes unauthorized Docker options, unsupported capabilities,
    invalid resource profiles, and shell-injection attempts.
    """

    def __init__(self, message: str, *, field: Optional[str] = None):
        super().__init__(message)
        self.field = field


class ArtifactTransferError(SandboxError):
    """Raised when artifact streaming fails."""

    def __init__(self, message: str, *, sandbox_id: Optional[str] = None,
                 artifact_path: Optional[str] = None):
        super().__init__(message)
        self.sandbox_id = sandbox_id
        self.artifact_path = artifact_path
