"""Trusted resource profiles for sandbox execution.

Profiles define CPU, memory, storage, PID, and timeout limits for
sandboxed workloads. All values are enforced by the Docker backend
via cgroup controls.

Memory-swap is set equal to memory, which effectively disables swap
(memory.swap.max=0 in cgroups v2). Swap is NOT counted as guaranteed
workload memory capacity.

Aggregate admission budget: 5 GB workload memory (1 GB reserved for
WSL2, Docker and supporting processes).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional


# ─── Profile Name Type ──────────────────────────────────────────


class ProfileName:
    """Constants for profile names."""

    CONSERVATIVE = "conservative"
    STANDARD = "standard"
    EXTENDED = "extended"


# ─── Resource Profile ───────────────────────────────────────────


@dataclass(frozen=True)
class ResourceProfile:
    """A trusted resource profile for sandbox execution.

    All byte values are in megabytes for clarity. The backend converts
    these to Docker CLI units (e.g., '768m', '3g').

    Attributes:
        name: Profile name.
        cpu_count: CPU quota (e.g., 0.5 = half a core).
        memory_mb: Memory limit in megabytes.
        workspace_tmpfs_mb: Workspace tmpfs size in megabytes.
        tmp_tmpfs_mb: /tmp tmpfs size in megabytes.
        pids_limit: Maximum number of processes.
        timeout_seconds: Default execution timeout.
        max_concurrent: Maximum concurrent sandboxes with this profile.
        exclusive: If True, no other sandboxes may run concurrently.
    """

    name: str
    cpu_count: float
    memory_mb: int
    workspace_tmpfs_mb: int
    tmp_tmpfs_mb: int
    pids_limit: int
    timeout_seconds: float
    max_concurrent: int
    exclusive: bool = False

    @property
    def memory_docker(self) -> str:
        """Memory limit in Docker CLI format (e.g., '768m', '3g')."""
        if self.memory_mb >= 1024 and self.memory_mb % 1024 == 0:
            return f"{self.memory_mb // 1024}g"
        return f"{self.memory_mb}m"

    @property
    def workspace_tmpfs_docker(self) -> str:
        """Workspace tmpfs size in Docker CLI format."""
        if self.workspace_tmpfs_mb >= 1024 and self.workspace_tmpfs_mb % 1024 == 0:
            return f"{self.workspace_tmpfs_mb // 1024}g"
        return f"{self.workspace_tmpfs_mb}m"

    @property
    def tmp_tmpfs_docker(self) -> str:
        """Tmp tmpfs size in Docker CLI format."""
        if self.tmp_tmpfs_mb >= 1024 and self.tmp_tmpfs_mb % 1024 == 0:
            return f"{self.tmp_tmpfs_mb // 1024}g"
        return f"{self.tmp_tmpfs_mb}m"

    @property
    def memory_bytes(self) -> int:
        """Memory limit in bytes."""
        return self.memory_mb * 1024 * 1024

    @property
    def workspace_tmpfs_bytes(self) -> int:
        """Workspace tmpfs size in bytes."""
        return self.workspace_tmpfs_mb * 1024 * 1024

    @property
    def tmp_tmpfs_bytes(self) -> int:
        """Tmp tmpfs size in bytes."""
        return self.tmp_tmpfs_mb * 1024 * 1024

    @property
    def total_memory_mb(self) -> int:
        """Total memory footprint including tmpfs (counts against cgroup limit)."""
        return self.memory_mb


# ─── Aggregate Admission ────────────────────────────────────────


AGGREGATE_WORKLOAD_MEMORY_BUDGET_MB = 5120  # 5 GB


# ─── Profile Registry ───────────────────────────────────────────


PROFILES: dict[str, ResourceProfile] = {
    ProfileName.CONSERVATIVE: ResourceProfile(
        name=ProfileName.CONSERVATIVE,
        cpu_count=0.5,
        memory_mb=768,
        workspace_tmpfs_mb=256,
        tmp_tmpfs_mb=64,
        pids_limit=64,
        timeout_seconds=300,  # 5 minutes
        max_concurrent=2,
        exclusive=False,
    ),
    ProfileName.STANDARD: ResourceProfile(
        name=ProfileName.STANDARD,
        cpu_count=1.0,
        memory_mb=3072,  # 3 GB
        workspace_tmpfs_mb=1024,
        tmp_tmpfs_mb=256,
        pids_limit=128,
        timeout_seconds=900,  # 15 minutes
        max_concurrent=1,
        exclusive=False,
    ),
    ProfileName.EXTENDED: ResourceProfile(
        name=ProfileName.EXTENDED,
        cpu_count=2.0,
        memory_mb=5120,  # 5 GB
        workspace_tmpfs_mb=2048,
        tmp_tmpfs_mb=512,
        pids_limit=256,
        timeout_seconds=1800,  # 30 minutes
        max_concurrent=1,
        exclusive=True,
    ),
}


def get_profile(name: str) -> ResourceProfile:
    """Get a resource profile by name.

    Args:
        name: Profile name ('conservative', 'standard', 'extended').

    Returns:
        The ResourceProfile.

    Raises:
        ConfigurationValidationError: If the profile name is unknown.
    """
    from .exceptions import ConfigurationValidationError

    if name not in PROFILES:
        raise ConfigurationValidationError(
            f"Unknown resource profile: {name}", field="profile_name"
        )
    return PROFILES[name]


def check_aggregate_admission(
    profiles: list[ResourceProfile],
) -> bool:
    """Check whether a set of profiles fits within the aggregate budget.

    Args:
        profiles: List of profiles to admit simultaneously.

    Returns:
        True if the aggregate memory fits within the budget.

    Note:
        This is a simplified admission check for M4.3.2. Full
        lifecycle-aware aggregate resource accounting is assigned to M4.3.4.
    """
    total_mb = sum(p.memory_mb for p in profiles)
    return total_mb <= AGGREGATE_WORKLOAD_MEMORY_BUDGET_MB


# ─── Admission Controller ───────────────────────────────────────


import threading


class AdmissionController:
    """Concurrency-safe aggregate resource admission controller.

    Tracks active sandbox memory reservations and denies admission when
    the aggregate would exceed the 5 GB budget.

    This is a process-lifetime controller. Durable cross-process
    reconciliation is assigned to M4.3.4.
    """

    def __init__(self, budget_mb: int = AGGREGATE_WORKLOAD_MEMORY_BUDGET_MB):
        self._budget = budget_mb
        self._lock = threading.Lock()
        self._active: dict[str, int] = {}  # sandbox_id -> memory_mb

    def admit(self, sandbox_id: str, memory_mb: int) -> bool:
        """Attempt to reserve memory for a sandbox.

        Thread-safe. Returns True if admitted, False if the aggregate
        would exceed the budget.
        """
        with self._lock:
            total = sum(self._active.values()) + memory_mb
            if total > self._budget:
                return False
            self._active[sandbox_id] = memory_mb
            return True

    def release(self, sandbox_id: str) -> None:
        """Release a sandbox's memory reservation.

        Idempotent — safe to call multiple times.
        """
        with self._lock:
            self._active.pop(sandbox_id, None)

    def active_total_mb(self) -> int:
        """Return the total currently reserved memory."""
        with self._lock:
            return sum(self._active.values())

    @property
    def budget_mb(self) -> int:
        return self._budget

    def active_count(self) -> int:
        """Return the number of active sandboxes."""
        with self._lock:
            return len(self._active)
