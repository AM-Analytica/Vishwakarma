"""Backend-independent ExecutionSandbox protocol and related types.

Defines the public contracts that agents and the control plane interact
with. No Docker-specific details are exposed. A future remote backend
(e.g., ECS Fargate) can implement this interface without changes to
Brahma, Dharma, or agent implementations.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Protocol, runtime_checkable, Iterator, Optional


# ─── Sandbox Handle ─────────────────────────────────────────────


@dataclass(frozen=True)
class SandboxHandle:
    """Opaque handle to a created sandbox.

    The handle is the only reference agents receive. It does not
    expose container IDs, PIDs, or any backend-specific identifiers.

    Attributes:
        sandbox_id: Unique sandbox identifier (UUID).
        task_id: Task that owns this sandbox.
        created_at: ISO 8601 creation timestamp.
        expires_at: ISO 8601 expiration timestamp.
    """

    sandbox_id: str
    task_id: str
    created_at: str
    expires_at: str


# ─── Execution Status ───────────────────────────────────────────


class ExecutionStatus(str, Enum):
    """Status of a sandbox execution."""

    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    TIMED_OUT = "timed_out"
    CANCELLED = "cancelled"
    FAILED = "failed"
    OOM_KILLED = "oom_killed"


# ─── Sandbox Info ───────────────────────────────────────────────


@dataclass(frozen=True)
class SandboxInfo:
    """Inspection information about a sandbox.

    Attributes:
        handle: The sandbox handle.
        status: Current sandbox status.
        image: Container image used.
        profile_name: Resource profile name.
        exit_code: Last execution exit code, if any.
    """

    handle: SandboxHandle
    status: str
    image: str
    profile_name: str
    exit_code: Optional[int] = None


# ─── Resource Usage ─────────────────────────────────────────────


@dataclass(frozen=True)
class ResourceUsage:
    """Measured resource usage of a sandbox execution.

    Attributes:
        cpu_seconds: CPU time consumed (user + system).
        memory_peak_bytes: Peak memory usage in bytes.
        memory_limit_bytes: Configured memory limit in bytes.
        pid_count: Number of processes at peak.
        pid_limit: Configured PID limit.
        disk_bytes_written: Bytes written to tmpfs (approximate).
        duration_seconds: Wall-clock duration.
    """

    cpu_seconds: float = 0.0
    memory_peak_bytes: int = 0
    memory_limit_bytes: int = 0
    pid_count: int = 0
    pid_limit: int = 0
    disk_bytes_written: int = 0
    duration_seconds: float = 0.0


# ─── Sandbox Capabilities ───────────────────────────────────────


@dataclass(frozen=True)
class SandboxCapabilities:
    """Discovered capabilities of the execution backend.

    Attributes:
        backend_name: Human-readable backend name (e.g., 'rootless-docker-wsl2').
        backend_version: Backend version string.
        docker_version: Docker server version, if applicable.
        rootless: True if running in rootless mode.
        cgroup_version: Cgroup version (1 or 2).
        available_profiles: Tuple of supported profile names.
        supports_artifact_streaming: True if artifact streaming is available.
        supports_resource_limits: True if CPU/memory/PID limits are enforced.
        supports_network_isolation: True if network can be disabled.
        supports_read_only_rootfs: True if read-only root filesystem is supported.
        docker_socket: Docker socket path (for verification).
        distribution: WSL2 distribution name (for verification).
    """

    backend_name: str
    backend_version: str
    docker_version: Optional[str] = None
    rootless: bool = False
    cgroup_version: Optional[int] = None
    available_profiles: tuple[str, ...] = ()
    supports_artifact_streaming: bool = False
    supports_resource_limits: bool = False
    supports_network_isolation: bool = False
    supports_read_only_rootfs: bool = False
    docker_socket: str = ""
    distribution: str = ""


# ─── ExecutionSandbox Protocol ──────────────────────────────────


@runtime_checkable
class ExecutionSandbox(Protocol):
    """Backend-independent sandbox execution interface.

    Implementations must:
    - Fail closed when mandatory controls are unavailable.
    - Not automatically fall back to restricted subprocess execution.
    - Use trusted ownership labels on all managed resources.
    - Not expose Docker-specific details through the interface.
    - Enforce bounded output capture.
    - Support timeout and cancellation.
    - Use targeted cleanup (never global prune).
    """

    def transfer_archive(self, handle: SandboxHandle, names: tuple[str, ...],
                         source: bytes | None = None) -> bytes:
        """Import a trusted snapshot or export a bounded untrusted archive."""
        ...

    def discover_capabilities(self) -> SandboxCapabilities:
        """Discover backend capabilities before executing workloads.

        Returns:
            SandboxCapabilities describing what the backend supports.

        Raises:
            BackendUnavailableError: If the backend is not reachable.
        """
        ...

    def create_sandbox(self, config: SandboxConfig) -> SandboxHandle:
        """Create a sandbox with the given trusted configuration.

        Args:
            config: Trusted sandbox configuration (profile, image, task_id).

        Returns:
            An opaque SandboxHandle.

        Raises:
            ConfigurationValidationError: If config is invalid.
            BackendUnavailableError: If the backend is not available.
            SandboxCreationError: If sandbox creation fails.
        """
        ...

    def execute(
        self,
        handle: SandboxHandle,
        request: ExecutionRequest,
    ) -> ExecutionResult:
        """Execute a command in an existing sandbox.

        Args:
            handle: Sandbox handle from create_sandbox.
            request: Execution request (command, timeout, output limits).

        Returns:
            ExecutionResult with exit code, bounded output, and metadata.

        Raises:
            SandboxTimeoutError: If execution exceeds timeout.
            SandboxCancellationError: If execution is cancelled.
            SandboxExecutionError: If execution fails.
        """
        ...

    def inspect(self, handle: SandboxHandle) -> SandboxInfo:
        """Inspect a sandbox's current state.

        Args:
            handle: Sandbox handle.

        Returns:
            SandboxInfo with current status and metadata.
        """
        ...

    def get_resource_usage(self, handle: SandboxHandle) -> ResourceUsage:
        """Get measured resource usage for a sandbox.

        Args:
            handle: Sandbox handle.

        Returns:
            ResourceUsage with measured metrics.
        """
        ...

    def cancel(self, handle: SandboxHandle) -> None:
        """Cancel an in-progress execution.

        This sends a termination signal to the sandbox. The container
        is killed independently of the calling process.

        Args:
            handle: Sandbox handle.

        Raises:
            SandboxCancellationError: If cancellation fails.
        """
        ...

    def stream_artifact(
        self,
        handle: SandboxHandle,
        artifact_path: str,
        max_bytes: int = 100_000_000,
    ) -> Iterator[ArtifactChunk]:
        """Stream an artifact from a sandbox in bounded chunks.

        Artifacts are treated as untrusted input. Only the requested
        path is streamed — no arbitrary host command execution.

        Args:
            handle: Sandbox handle.
            artifact_path: Path within the sandbox workspace.
            max_bytes: Maximum total bytes to transfer.

        Yields:
            ArtifactChunk objects.

        Raises:
            ArtifactTransferError: If streaming fails.
        """
        ...

    def destroy(self, handle: SandboxHandle) -> None:
        """Destroy a sandbox and clean up all associated resources.

        Cleanup is idempotent and targeted — only Vishwakarma-owned
        resources are removed. Never uses global Docker prune.

        Args:
            handle: Sandbox handle.

        Raises:
            SandboxDestructionError: If destruction fails.
        """
        ...


# Import here to avoid circular dependency at module load time
from .models import SandboxConfig, ExecutionRequest, ExecutionResult, ArtifactChunk  # noqa: E402
