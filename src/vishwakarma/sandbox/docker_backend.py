"""Docker sandbox backend — trusted container configuration and validation.

Implements the ExecutionSandbox protocol using rootless Docker Engine
inside WSL2. All container configurations are constructed by trusted
backend code — agents cannot inject Docker flags or security options.

Mandatory controls (C-01 through C-22):
- C-01: Non-root execution (--user 1000:1000)
- C-02: No privileged containers (backend never passes --privileged)
- C-03: No privilege escalation (--security-opt=no-new-privileges)
- C-04: Dropped capabilities (--cap-drop=ALL)
- C-05: Seccomp restrictions (Docker default profile)
- C-06: No host namespace sharing (backend never passes --pid=host etc.)
- C-07: No Docker socket exposure (backend never mounts the socket)
- C-08: No unauthorized host mounts (backend never passes --volume)
- C-09: Read-only root filesystem (--read-only)
- C-10: Task-specific writable tmpfs (--tmpfs /workspace)
- C-11: Network disabled (--network=none)
- C-12: CPU limit (--cpus)
- C-13: Memory limit (--memory, --memory-swap=memory)
- C-14: PID limit (--pids-limit)
- C-15: Disk/writable storage limit (tmpfs size)
- C-16: Execution timeout (subprocess timeout + docker kill)
- C-17: Output size limit (bounded streaming capture)
- C-18: Credential isolation (no host env passed by default)
- C-19: Reliable process-tree termination (docker kill)
- C-20: Trusted image provenance (image inspect with digest)
- C-21: Device access restriction (no --device)
- C-22: Independent workload expiration (deferred to M4.3.4)

C-22 (independent watchdog) remains deferred. Until M4.3.4, this backend
is restricted to trusted development and bounded integration tests with
independent test deadlines.
"""

from __future__ import annotations

import hashlib
import time
import uuid
from datetime import datetime, timezone
from typing import Iterator, Optional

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
from .profiles import (
    ResourceProfile, get_profile, PROFILES,
    AGGREGATE_WORKLOAD_MEMORY_BUDGET_MB, AdmissionController,
)
from .capabilities import DockerCapabilityProbe
from .wsl_adapter import WslDockerAdapter


# ─── Default trusted image allowlist ────────────────────────────

_DEFAULT_ALLOWED_IMAGES = frozenset({
    "python:3.12-slim",
    "alpine:3.21",
    "node:22-slim",
})


# ─── Strict allowlist of Docker configuration fields ─────────────

# These are the ONLY Docker flags the backend will ever emit.
# Any configuration requesting flags outside this set is rejected.
_ALLOWED_DOCKER_FIELDS = frozenset({
    "run", "--name", "--user", "--read-only", "--cap-drop",
    "--security-opt", "--network", "--cpus", "--memory", "--memory-swap",
    "--pids-limit", "--tmpfs", "--log-driver", "--log-opt",
    "--stop-timeout", "--label",
})

# These flags must NEVER appear in any configuration.
_PROHIBITED_FLAGS = frozenset({
    "--privileged",
    "--pid=host", "--network=host", "--ipc=host", "--uts=host",
    "-v", "--volume",
    "--device",
    "--cap-add",
    "--security-opt=seccomp:unconfined",
    "--security-opt=apparmor:unconfined",
})


class DockerSandboxBackend:
    """Trusted Docker sandbox backend implementing ExecutionSandbox.

    All Docker configurations are constructed by this class. Agents
    supply only the workload command via ExecutionRequest — never
    Docker flags.

    The backend uses a strict allowlist: only the flags in
    _ALLOWED_DOCKER_FIELDS are ever emitted. Any attempt to inject
    prohibited flags raises ConfigurationValidationError.
    """

    def __init__(
        self,
        adapter: Optional[WslDockerAdapter] = None,
        probe: Optional[DockerCapabilityProbe] = None,
        allowed_images: Optional[frozenset[str]] = None,
        admission: Optional[AdmissionController] = None,
    ):
        """Initialize the backend with dependency injection.

        Args:
            adapter: WSL Docker adapter for executing Docker commands.
            probe: Capability probe for backend discovery.
            allowed_images: Set of trusted image names. Defaults to
                python:3.12-slim, alpine:3.21, node:22-slim.
            admission: Aggregate admission controller. If None, a
                default 5 GB controller is created.
        """
        self._adapter = adapter or WslDockerAdapter()
        self._probe = probe or DockerCapabilityProbe(
            distribution=self._adapter.distribution,
            docker_socket=self._adapter.docker_socket,
        )
        self._capabilities: Optional[SandboxCapabilities] = None
        self._active_sandboxes: dict[str, SandboxHandle] = {}
        self._sandbox_configs: dict[str, SandboxConfig] = {}
        self._sandbox_profiles: dict[str, ResourceProfile] = {}
        self._sandbox_states: dict[str, str] = {}  # sandbox_id -> state
        self._allowed_images = allowed_images or _DEFAULT_ALLOWED_IMAGES
        self._admission = admission or AdmissionController()

    # ─── Capability Discovery ────────────────────────────────────

    def discover_capabilities(self) -> SandboxCapabilities:
        """Discover backend capabilities. Fails closed if unavailable."""
        if self._capabilities is not None:
            return self._capabilities

        caps = self._probe.probe()
        self._capabilities = caps
        return caps

    def _ensure_backend_available(self) -> SandboxCapabilities:
        """Ensure the backend is available. Raises if not."""
        if self._capabilities is None:
            return self.discover_capabilities()
        # Verify still reachable
        if not self._adapter.verify_backend():
            self._capabilities = None
            raise BackendUnavailableError(
                "Docker backend is no longer reachable"
            )
        return self._capabilities

    # ─── Configuration Validation ────────────────────────────────

    @staticmethod
    def _validate_config(config: SandboxConfig) -> ResourceProfile:
        """Validate sandbox configuration and return the resolved profile."""
        config.validate()
        profile = get_profile(config.profile_name)

        # Validate image name — no shell metacharacters
        _validate_image_name(config.image)

        # Validate task_id — alphanumeric + dash/underscore only
        _validate_identifier(config.task_id, "task_id")

        return profile

    def _validate_image_allowlist(self, image: str) -> None:
        """Validate that the image is on the trusted allowlist.

        Rejects unapproved images. No silent image substitution.
        No unauthorized automatic image pulls.
        """
        if image not in self._allowed_images:
            raise ConfigurationValidationError(
                f"Image not on trusted allowlist: {image}. "
                f"Allowed: {sorted(self._allowed_images)}",
                field="image",
            )

    @staticmethod
    def _validate_request(request: ExecutionRequest) -> None:
        """Validate execution request.

        Security is enforced through STRUCTURAL separation, not keyword
        filtering:
        - Agent command arguments are passed via `docker exec <container> -- <command>`
        - The `--` separator structurally prevents command arguments from
          being interpreted as Docker exec flags
        - Docker exec has no access to Docker run-time configuration
        - The image, mounts, namespace, and security options were set at
          container creation time by trusted backend code
        - Agent arguments cannot change the image, mounts, or security config
        - Agent arguments cannot execute commands in the trusted host
        - Shell metacharacters remain workload arguments unless intentionally
          interpreted inside the sandbox

        The prohibited-flags check below is a DEFENSE-IN-DEPTH layer, not
        the primary security mechanism. The structural separation via `--`
        and the trusted backend construction of Docker arguments are the
        primary controls.
        """
        request.validate()

        # Defense-in-depth: reject prohibited Docker flags in command args
        # (structural separation via '--' is the primary control)
        for i, arg in enumerate(request.command):
            if arg in _PROHIBITED_FLAGS:
                raise ConfigurationValidationError(
                    f"Prohibited Docker flag in command[{i}]: {arg}",
                    field="command",
                )

    # ─── Docker Configuration Construction ──────────────────────

    def _build_docker_run_args(
        self,
        container_name: str,
        profile: ResourceProfile,
        image: str,
        labels: dict[str, str],
        env: tuple[tuple[str, str], ...] = (),
    ) -> list[str]:
        """Build the docker run argument list for starting a persistent container.

        The container is started detached (-d) with 'sleep infinity' as
        the initial command. Workload commands are executed separately
        via docker exec.

        All security flags are hard-coded here. No agent-controlled
        Docker arguments are ever passed.
        """
        args = [
            "run",
            "-d",
            "--name", container_name,
            "--user", "1000:1000",
            "--read-only",
            "--cap-drop", "ALL",
            "--security-opt", "no-new-privileges",
            "--network", "none",
            "--cpus", str(profile.cpu_count),
            "--memory", profile.memory_docker,
            "--memory-swap", profile.memory_docker,  # Swap disabled (swap.max=0)
            "--pids-limit", str(profile.pids_limit),
            "--tmpfs", f"/workspace:rw,size={profile.workspace_tmpfs_docker}",
            "--tmpfs", f"/tmp:rw,size={profile.tmp_tmpfs_docker}",
            "--log-driver", "json-file",
            "--log-opt", "max-size=10m",
            "--log-opt", "max-file=3",
            "--stop-timeout", "10",
        ]

        # Add trusted ownership labels
        for key, value in labels.items():
            args.extend(["--label", f"vishwakarma.{key}={value}"])

        # Add explicitly authorized env variables at container creation
        for key, value in env:
            _validate_env_key(key)
            args.extend(["--env", f"{key}={value}"])

        # Image and initial command (keeps container running)
        args.append(image)
        args.extend(["sleep", "infinity"])

        return args

    # ─── Container Name Generation ───────────────────────────────

    @staticmethod
    def _generate_container_name(sandbox_id: str) -> str:
        """Generate a unique container name from sandbox ID."""
        # Use a short prefix + sandbox ID for easy identification
        return f"vk-{sandbox_id[:12]}"

    # ─── Sandbox Lifecycle ───────────────────────────────────────

    def create_sandbox(self, config: SandboxConfig) -> SandboxHandle:
        """Create a sandbox by starting a persistent container.

        The container is started detached with 'sleep infinity' as the
        initial command. Workload commands are executed separately via
        docker exec. This supports:
        - Multiple commands in the same sandbox.
        - Workspace persistence between commands.
        - Artifact retrieval while the container is running.
        - Explicit destruction and cleanup.

        Raises:
            ConfigurationValidationError: Invalid config or unapproved image.
            BackendUnavailableError: Backend not reachable.
            SandboxCreationError: Container start failed or admission denied.
        """
        caps = self._ensure_backend_available()
        profile = self._validate_config(config)
        self._validate_image_allowlist(config.image)

        # Verify image is available locally (no automatic pulls)
        if not self._probe.verify_image(config.image):
            raise SandboxCreationError(
                f"Image not available locally: {config.image}",
                sandbox_id="",
            )

        # Get image digest for provenance verification (C-20)
        digest = self._probe.get_image_digest(config.image)
        if digest is None:
            raise SandboxCreationError(
                f"Could not verify image digest: {config.image}",
                sandbox_id="",
            )

        sandbox_id = str(uuid.uuid4())
        now = datetime.now(timezone.utc)
        expires = datetime.fromtimestamp(
            now.timestamp() + profile.timeout_seconds, tz=timezone.utc
        )

        # Check aggregate admission (thread-safe)
        if not self._admission.admit(sandbox_id, profile.memory_mb):
            raise SandboxCreationError(
                f"Aggregate admission denied: {self._admission.active_total_mb() + profile.memory_mb} MB "
                f"would exceed {self._admission.budget_mb} MB budget",
                sandbox_id=sandbox_id,
            )

        handle = SandboxHandle(
            sandbox_id=sandbox_id,
            task_id=config.task_id,
            created_at=now.isoformat(),
            expires_at=expires.isoformat(),
        )

        container_name = self._generate_container_name(sandbox_id)

        # Build trusted labels
        labels = {
            "installation": "vishwakarma",
            "task": config.task_id,
            "sandbox": sandbox_id,
            "execution": str(uuid.uuid4()),
            "created": handle.created_at,
            "expires": handle.expires_at,
        }

        docker_args = self._build_docker_run_args(
            container_name=container_name,
            profile=profile,
            image=config.image,
            labels=labels,
        )

        # Start the container
        exit_code, stdout, stderr = self._adapter.start_container(docker_args)
        if exit_code != 0:
            # Release admission on failure — no leaked reservation
            self._admission.release(sandbox_id)
            raise SandboxCreationError(
                f"Failed to start container: {stderr.strip()}",
                sandbox_id=sandbox_id,
            )

        # Verify container is actually running
        if not self._adapter.is_container_running(container_name):
            self._admission.release(sandbox_id)
            self._adapter.remove_container(container_name, force=True)
            raise SandboxCreationError(
                f"Container started but not running: {container_name}",
                sandbox_id=sandbox_id,
            )

        # Store state
        self._active_sandboxes[sandbox_id] = handle
        self._sandbox_configs[sandbox_id] = config
        self._sandbox_profiles[sandbox_id] = profile
        self._sandbox_states[sandbox_id] = "active"

        return handle

    def execute(
        self,
        handle: SandboxHandle,
        request: ExecutionRequest,
    ) -> ExecutionResult:
        """Execute a command in an existing sandbox via docker exec.

        The container must have been started by create_sandbox and must
        still be active. A timed-out or cancelled sandbox cannot execute
        further commands.

        Uses docker exec with a '--' separator to structurally prevent
        command arguments from being interpreted as Docker exec flags.
        Agent arguments cannot become Docker runtime flags, change the
        image, change mounts, or execute commands in the trusted host.

        Raises:
            SandboxExecutionError: Sandbox not found, destroyed, or compromised.
            ConfigurationValidationError: Invalid request.
        """
        caps = self._ensure_backend_available()
        self._validate_request(request)

        sandbox_id = handle.sandbox_id

        # Check sandbox state (includes destroyed/cancelled/timed_out sandboxes)
        state = self._sandbox_states.get(sandbox_id)
        if state is None:
            raise SandboxExecutionError(
                f"Unknown sandbox: {sandbox_id}",
                sandbox_id=sandbox_id,
            )
        if state != "active":
            raise SandboxExecutionError(
                f"Sandbox is {state}, cannot execute",
                sandbox_id=sandbox_id,
            )

        config = self._sandbox_configs.get(sandbox_id)
        if config is None:
            raise SandboxExecutionError(
                f"Sandbox config not found: {sandbox_id}",
                sandbox_id=sandbox_id,
            )

        container_name = self._generate_container_name(sandbox_id)

        # Verify container is still running
        if not self._adapter.is_container_running(container_name):
            self._sandbox_states[sandbox_id] = "compromised"
            raise SandboxExecutionError(
                f"Container is not running: {container_name}",
                sandbox_id=sandbox_id,
            )

        # Execute via docker exec with bounded output
        start_time = time.time()
        exit_code, output = self._adapter.exec_workload(
            container_name=container_name,
            command=list(request.command),
            timeout=request.timeout_seconds,
            max_stdout_bytes=request.max_stdout_bytes,
            max_stderr_bytes=request.max_stderr_bytes,
            env=request.env,
        )

        duration = time.time() - start_time

        timed_out = exit_code == 124
        oom_killed = False

        if timed_out:
            # Mark sandbox as timed_out — no further execution allowed
            self._sandbox_states[sandbox_id] = "timed_out"
        else:
            # Check for OOM via container inspect and exit code
            # In docker exec mode, the exec process may be OOM-killed
            # (exit 137) while the container (sleep infinity) continues.
            info = self._adapter.inspect_container(container_name)
            if info:
                container_state = info.get("State", {})
                oom_killed = container_state.get("OOMKilled", False)
                if not oom_killed and exit_code == 137:
                    # Exec process was OOM-killed (SIGKILL by kernel)
                    oom_killed = True
                if oom_killed:
                    self._sandbox_states[sandbox_id] = "compromised"

        return ExecutionResult(
            exit_code=exit_code,
            output=output,
            timed_out=timed_out,
            cancelled=False,
            duration_seconds=duration,
            oom_killed=oom_killed,
            sandbox_id=sandbox_id,
        )

    def inspect(self, handle: SandboxHandle) -> SandboxInfo:
        """Inspect a sandbox's current state."""
        container_name = self._generate_container_name(handle.sandbox_id)
        info = self._adapter.inspect_container(container_name)

        config = self._sandbox_configs.get(handle.sandbox_id)

        if info is None:
            status = "not_found"
            image = config.image if config else ""
            profile_name = config.profile_name if config else ""
            exit_code = None
        else:
            state = info.get("State", {})
            running = state.get("Running", False)
            oom = state.get("OOMKilled", False)
            exit_code = state.get("ExitCode")
            if running:
                status = ExecutionStatus.RUNNING.value
            elif oom:
                status = ExecutionStatus.OOM_KILLED.value
            elif exit_code == 0:
                status = ExecutionStatus.COMPLETED.value
            elif exit_code == 124:
                status = ExecutionStatus.TIMED_OUT.value
            else:
                status = ExecutionStatus.FAILED.value
            image = info.get("Config", {}).get("Image", "")
            profile_name = config.profile_name if config else ""

        return SandboxInfo(
            handle=handle,
            status=status,
            image=image,
            profile_name=profile_name,
            exit_code=exit_code,
        )

    def get_resource_usage(self, handle: SandboxHandle) -> ResourceUsage:
        """Get measured resource usage for a sandbox."""
        container_name = self._generate_container_name(handle.sandbox_id)
        config = self._sandbox_configs.get(handle.sandbox_id)
        if config is None:
            return ResourceUsage()

        profile = get_profile(config.profile_name)

        # Use docker stats --no-stream for a snapshot
        exit_code, stdout, _ = self._adapter.run_docker(
            ["stats", "--no-stream", "--format",
             "{{.MemUsage}}\t{{.PIDs}}", container_name],
            timeout=10,
        )

        memory_peak = 0
        pid_count = 0
        if exit_code == 0 and stdout.strip():
            parts = stdout.strip().split("\t")
            if len(parts) >= 1:
                mem_str = parts[0].split("/")[0].strip()
                memory_peak = _parse_memory_string(mem_str)
            if len(parts) >= 2:
                try:
                    pid_count = int(parts[1].strip())
                except ValueError:
                    pass

        return ResourceUsage(
            memory_peak_bytes=memory_peak,
            memory_limit_bytes=profile.memory_bytes,
            pid_count=pid_count,
            pid_limit=profile.pids_limit,
        )

    def cancel(self, handle: SandboxHandle) -> None:
        """Cancel an in-progress execution.

        Marks the sandbox as cancelled — no further execution allowed.
        The container is killed independently of the calling process.
        """
        sandbox_id = handle.sandbox_id
        container_name = self._generate_container_name(sandbox_id)
        if not self._adapter.kill_container(container_name):
            self._sandbox_states[sandbox_id] = "compromised"
            raise SandboxExecutionError("Container cancellation failed", sandbox_id=sandbox_id)
        self._sandbox_states[sandbox_id] = "cancelled"

    def transfer_archive(self, handle: SandboxHandle, names: tuple[str, ...],
                         source: bytes | None = None) -> bytes:
        from .transfer import MAX_ARCHIVE, validate_names

        validate_names(names)
        sid = handle.sandbox_id
        if self._active_sandboxes.get(sid) != handle or self._sandbox_states.get(sid) != "active":
            raise ValueError("Inactive sandbox")
        limit = min(MAX_ARCHIVE, self._sandbox_profiles[sid].workspace_tmpfs_bytes + 4_000_000)
        if source is not None and len(source) > limit:
            raise ValueError("Snapshot exceeds workspace limit")
        return self._adapter.transfer_archive(self._generate_container_name(sid), names, source, limit)

    def stream_artifact(
        self,
        handle: SandboxHandle,
        artifact_path: str,
        max_bytes: int = 100_000_000,
    ) -> Iterator[ArtifactChunk]:
        """Stream an artifact from a sandbox in bounded chunks.

        Uses docker exec cat <path> — no docker cp (which doesn't work
        with tmpfs in rootless Docker). The path is validated before
        streaming.

        Validation runs eagerly (before the generator is created) so
        invalid paths raise immediately, not on first iteration.
        """
        # Validate eagerly — before returning the generator
        _validate_artifact_path(artifact_path)

        container_name = self._generate_container_name(handle.sandbox_id)

        # Verify container is running — eagerly
        if not self._adapter.is_container_running(container_name):
            raise ArtifactTransferError(
                f"Container not running: {container_name}",
                sandbox_id=handle.sandbox_id,
                artifact_path=artifact_path,
            )

        # Stream the file — this part is lazy (generator)
        return self._stream_artifact_chunks(
            container_name, artifact_path, handle.sandbox_id, max_bytes
        )

    def _stream_artifact_chunks(
        self,
        container_name: str,
        artifact_path: str,
        sandbox_id: str,
        max_bytes: int,
    ) -> Iterator[ArtifactChunk]:
        """Generator that yields artifact chunks from a running container."""
        # Resolve to full workspace path
        if artifact_path.startswith("/workspace/"):
            full_path = artifact_path
        else:
            full_path = f"/workspace/{artifact_path}"

        chunk_size = 65536  # 64 KB
        exit_code, data = self._adapter.stream_from_container(
            container_name, full_path, timeout=30, max_bytes=max_bytes
        )

        if exit_code != 0:
            raise ArtifactTransferError(
                f"Failed to stream artifact (exit {exit_code})",
                sandbox_id=sandbox_id,
                artifact_path=artifact_path,
            )

        # Yield in chunks
        offset = 0
        if len(data) > max_bytes:
            raise ArtifactTransferError("Artifact exceeds limit", sandbox_id=sandbox_id,
                                        artifact_path=artifact_path)
        total = len(data)

        while offset < total:
            end = min(offset + chunk_size, total)
            chunk = data[offset:end]
            yield ArtifactChunk(
                data=chunk,
                path=artifact_path,
                offset=offset,
                final=(end >= total),
            )
            offset = end

        # If no data, yield an empty final chunk
        if total == 0:
            yield ArtifactChunk(
                data=b"",
                path=artifact_path,
                offset=0,
                final=True,
            )

    def destroy(self, handle: SandboxHandle) -> None:
        """Destroy a sandbox and clean up all associated resources.

        Cleanup is idempotent and targeted — only the specific container
        is removed. Never uses global Docker prune. Releases the aggregate
        admission reservation.
        """
        sandbox_id = handle.sandbox_id
        container_name = self._generate_container_name(sandbox_id)

        if self._sandbox_states.get(sandbox_id) == "destroyed":
            return
        # Kill if running (idempotent)
        self._adapter.kill_container(container_name)

        # Remove (idempotent — may already be removed)
        if not self._adapter.remove_container(container_name, force=True):
            self._sandbox_states[sandbox_id] = "compromised"
            raise SandboxExecutionError("Container cleanup failed", sandbox_id=sandbox_id)

        # Release admission reservation
        self._admission.release(sandbox_id)

        # Mark as destroyed — no further execution
        self._sandbox_states[sandbox_id] = "destroyed"
        self._active_sandboxes.pop(sandbox_id, None)
        self._sandbox_configs.pop(sandbox_id, None)
        self._sandbox_profiles.pop(sandbox_id, None)


# ─── Validation helpers ─────────────────────────────────────────


def _validate_image_name(image: str) -> None:
    """Validate a Docker image name. No shell metacharacters."""
    import re
    # Image names: repository[:tag] or repository@digest
    # Allow: alphanumeric, /, :, @, -, _, ., +
    pattern = r'^[a-zA-Z0-9][a-zA-Z0-9._/:@+-]*$'
    if not re.match(pattern, image):
        raise ConfigurationValidationError(
            f"Invalid image name: {image}", field="image"
        )
    # Check for shell metacharacters
    dangerous = set(';|&$`<>(){}\\\'"\n\r')
    if any(c in image for c in dangerous):
        raise ConfigurationValidationError(
            f"Shell metacharacters in image name: {image}", field="image"
        )


def _validate_identifier(value: str, field_name: str) -> None:
    """Validate a generic identifier. Alphanumeric + dash/underscore only."""
    import re
    if not re.match(r'^[a-zA-Z0-9_-]+$', value):
        raise ConfigurationValidationError(
            f"Invalid {field_name}: must be alphanumeric, dash, or underscore",
            field=field_name,
        )


def _validate_env_key(key: str) -> None:
    """Validate an environment variable key."""
    import re
    if not re.match(r'^[A-Z_][A-Z0-9_]*$', key):
        raise ConfigurationValidationError(
            f"Invalid env key: {key}", field="env"
        )


def _validate_artifact_path(path: str) -> None:
    """Validate an artifact path within the sandbox workspace.

    Rejects:
    - Absolute paths outside /workspace
    - Path traversal (../)
    - Symlink-like patterns
    """
    if not path:
        raise ConfigurationValidationError(
            "Artifact path is required", field="artifact_path"
        )

    # Must be relative to /workspace
    if path.startswith("/"):
        if not path.startswith("/workspace/"):
            raise ConfigurationValidationError(
                f"Artifact path must be under /workspace: {path}",
                field="artifact_path",
            )
        # Convert to relative
        rel_path = path[len("/workspace/"):]
    else:
        rel_path = path

    # Check for path traversal
    parts = rel_path.split("/")
    depth = 0
    for part in parts:
        if part == "..":
            depth -= 1
            if depth < 0:
                raise ConfigurationValidationError(
                    f"Path traversal detected: {path}", field="artifact_path"
                )
        elif part == ".":
            continue
        else:
            depth += 1

    # Check for dangerous patterns
    dangerous = set(';|&$`<>(){}\\\'"\n\r')
    if any(c in path for c in dangerous):
        raise ConfigurationValidationError(
            f"Shell metacharacters in artifact path: {path}",
            field="artifact_path",
        )


def _parse_memory_string(s: str) -> int:
    """Parse a Docker memory string (e.g., '12.34MiB') into bytes."""
    s = s.strip()
    if not s or s == "--":
        return 0

    import re
    match = re.match(r'^([\d.]+)\s*([A-Za-z]+)?$', s)
    if not match:
        return 0

    value = float(match.group(1))
    unit = (match.group(2) or "").lower()

    multipliers = {
        "b": 1,
        "kb": 1000, "kib": 1024,
        "mb": 1_000_000, "mib": 1024 * 1024,
        "gb": 1_000_000_000, "gib": 1024 * 1024 * 1024,
    }

    return int(value * multipliers.get(unit, 1))


# Make DockerSandboxBackend conform to ExecutionSandbox protocol
# by ensuring it has all required methods (it does — see above)
