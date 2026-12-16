"""Typed, immutable configuration and result models for sandbox execution.

All models are frozen dataclasses. Configuration models are validated at
construction time. Result models capture runtime evidence.

Design principles:
- Trusted sandbox configuration is separate from untrusted workload arguments.
- Byte units are explicit and consistent internally.
- Output limits refer to retained payload bytes, not total Python process memory.
- No Docker-specific implementation details leak through these models.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional


# ─── Sandbox Configuration ──────────────────────────────────────


@dataclass(frozen=True)
class SandboxConfig:
    """Trusted configuration for creating a sandbox.

    All fields are set by the trusted control plane. Agents cannot
    modify any of these values.

    Attributes:
        profile_name: Resource profile name ('conservative', 'standard', 'extended').
        image: Trusted container image (digest-pinned recommended).
        task_id: Unique task identifier for ownership tracking.
        workflow_id: Optional workflow identifier.
        correlation_id: Optional correlation identifier.
    """

    profile_name: str
    image: str
    task_id: str
    workflow_id: Optional[str] = None
    correlation_id: Optional[str] = None

    def validate(self) -> None:
        """Validate configuration fields. Raises ConfigurationValidationError."""
        from .exceptions import ConfigurationValidationError

        if not self.profile_name:
            raise ConfigurationValidationError(
                "profile_name is required", field="profile_name"
            )
        if not self.image:
            raise ConfigurationValidationError(
                "image is required", field="image"
            )
        if not self.task_id:
            raise ConfigurationValidationError(
                "task_id is required", field="task_id"
            )


# ─── Execution Request ──────────────────────────────────────────


@dataclass(frozen=True)
class ExecutionRequest:
    """A request to execute a command in an existing sandbox.

    The command is the ONLY agent-supplied input. All sandbox security
    configuration is set by the trusted control plane via SandboxConfig.

    Attributes:
        command: Workload command as an argv list (e.g., ['python', '-m', 'pytest']).
        timeout_seconds: Maximum execution time.
        max_stdout_bytes: Maximum retained stdout payload (default 10 MB).
        max_stderr_bytes: Maximum retained stderr payload (default 10 MB).
        env: Optional environment variables to pass to the workload.
            These are explicitly authorized variables only — host env
            is never inherited by default.
    """

    command: tuple[str, ...]
    timeout_seconds: float = 300.0
    max_stdout_bytes: int = 10_000_000  # 10 MB
    max_stderr_bytes: int = 10_000_000  # 10 MB
    env: tuple[tuple[str, str], ...] = field(default_factory=tuple)

    def validate(self) -> None:
        """Validate request fields. Raises ConfigurationValidationError."""
        from .exceptions import ConfigurationValidationError

        if not self.command:
            raise ConfigurationValidationError(
                "command is required", field="command"
            )
        if not isinstance(self.command, tuple):
            raise ConfigurationValidationError(
                "command must be a tuple", field="command"
            )
        for i, arg in enumerate(self.command):
            if not isinstance(arg, str):
                raise ConfigurationValidationError(
                    f"command[{i}] must be a string", field="command"
                )
        if self.timeout_seconds <= 0:
            raise ConfigurationValidationError(
                "timeout_seconds must be positive", field="timeout_seconds"
            )
        if self.max_stdout_bytes <= 0:
            raise ConfigurationValidationError(
                "max_stdout_bytes must be positive", field="max_stdout_bytes"
            )
        if self.max_stderr_bytes <= 0:
            raise ConfigurationValidationError(
                "max_stderr_bytes must be positive", field="max_stderr_bytes"
            )

        # Validate env keys — no shell metacharacters in keys
        for key, value in self.env:
            if not isinstance(key, str) or not isinstance(value, str):
                raise ConfigurationValidationError(
                    "env entries must be (str, str) tuples", field="env"
                )
            if "=" in key:
                raise ConfigurationValidationError(
                    f"env key contains '=': {key}", field="env"
                )


# ─── Output Capture ─────────────────────────────────────────────


@dataclass(frozen=True)
class OutputLimitExceeded:
    """Metadata about output limit enforcement.

    Attributes:
        stdout_truncated: True if stdout exceeded max_stdout_bytes.
        stderr_truncated: True if stderr exceeded max_stderr_bytes.
        stdout_original_bytes: Original stdout size before truncation (approximate).
        stderr_original_bytes: Original stderr size before truncation (approximate).
    """

    stdout_truncated: bool = False
    stderr_truncated: bool = False
    stdout_original_bytes: int = 0
    stderr_original_bytes: int = 0


@dataclass(frozen=True)
class OutputCapture:
    """Bounded output capture from execution.

    The payload bytes are limited to max_stdout_bytes and max_stderr_bytes.
    These limits refer to retained payload bytes, not total Python process
    memory (which includes interpreter overhead, buffering, etc.).

    Attributes:
        stdout: Retained stdout bytes (may be truncated).
        stderr: Retained stderr bytes (may be truncated).
        limit_exceeded: Metadata about any truncation.
    """

    stdout: bytes
    stderr: bytes
    limit_exceeded: OutputLimitExceeded = field(default_factory=OutputLimitExceeded)


# ─── Execution Result ───────────────────────────────────────────


@dataclass(frozen=True)
class ExecutionResult:
    """Result of a sandbox execution.

    Attributes:
        exit_code: Process exit code (0 = success, 124 = timeout, 137 = OOM).
        output: Bounded stdout/stderr capture.
        timed_out: True if execution was terminated due to timeout.
        cancelled: True if execution was cancelled.
        duration_seconds: Wall-clock execution time.
        oom_killed: True if the container was OOM-killed.
        sandbox_id: The sandbox that executed the command.
    """

    exit_code: int
    output: OutputCapture
    timed_out: bool = False
    cancelled: bool = False
    duration_seconds: float = 0.0
    oom_killed: bool = False
    sandbox_id: str = ""


# ─── Artifact Streaming ─────────────────────────────────────────


@dataclass(frozen=True)
class ArtifactChunk:
    """A bounded chunk of artifact data streamed from a sandbox.

    Attributes:
        data: Raw bytes (bounded by max_chunk_bytes).
        path: The artifact path this chunk belongs to.
        offset: Byte offset within the artifact.
        final: True if this is the last chunk for this path.
    """

    data: bytes
    path: str
    offset: int = 0
    final: bool = False


@dataclass(frozen=True)
class ArtifactStreamResult:
    """Result of streaming an artifact from a sandbox.

    Attributes:
        path: The artifact path that was streamed.
        total_bytes: Total bytes transferred.
        sha256: SHA-256 hash of the transferred content.
        truncated: True if the artifact exceeded max_bytes.
    """

    path: str
    total_bytes: int
    sha256: str
    truncated: bool = False
