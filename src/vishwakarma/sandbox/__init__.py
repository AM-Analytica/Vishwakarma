"""Sandbox execution package — backend-independent OS-level isolation.

Provides the ExecutionSandbox protocol, typed configuration/result models,
trusted resource profiles, runtime capability discovery, and a rootless
Docker Engine backend via WSL2.

Security properties:
- Trusted backend constructs all Docker configurations.
- Agents supply only workload command arguments.
- No agent-controlled Docker runtime flags.
- No shell interpolation (wsl.exe --exec).
- Bounded streaming output capture.
- Read-only root filesystem with bounded tmpfs.
- Network disabled by default.
- Ownership-based resource discovery and targeted cleanup.
- Fail-closed when mandatory controls are unavailable.
"""

from __future__ import annotations

from .interfaces import (
    ExecutionSandbox,
    SandboxHandle,
    ExecutionStatus,
    SandboxInfo,
    ResourceUsage,
    SandboxCapabilities,
)
from .models import (
    SandboxConfig,
    ExecutionRequest,
    ExecutionResult,
    OutputCapture,
    OutputLimitExceeded,
    ArtifactChunk,
    ArtifactStreamResult,
)
from .exceptions import (
    SandboxError,
    SandboxCreationError,
    SandboxExecutionError,
    SandboxTimeoutError,
    SandboxCancellationError,
    SandboxDestructionError,
    BackendUnavailableError,
    ConfigurationValidationError,
    ArtifactTransferError,
)
from .profiles import ResourceProfile, ProfileName, PROFILES
from .capabilities import DockerCapabilityProbe

__all__ = [
    "ExecutionSandbox",
    "SandboxHandle",
    "ExecutionStatus",
    "SandboxInfo",
    "ResourceUsage",
    "SandboxCapabilities",
    "SandboxConfig",
    "ExecutionRequest",
    "ExecutionResult",
    "OutputCapture",
    "OutputLimitExceeded",
    "ArtifactChunk",
    "ArtifactStreamResult",
    "SandboxError",
    "SandboxCreationError",
    "SandboxExecutionError",
    "SandboxTimeoutError",
    "SandboxCancellationError",
    "SandboxDestructionError",
    "BackendUnavailableError",
    "ConfigurationValidationError",
    "ArtifactTransferError",
    "ResourceProfile",
    "ProfileName",
    "PROFILES",
    "DockerCapabilityProbe",
]
