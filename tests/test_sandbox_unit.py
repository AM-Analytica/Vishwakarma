"""Unit tests for sandbox configuration validation, profiles, and models.

These tests are deterministic and do not require Docker or WSL2.
They cover:
- Configuration validation (positive and negative)
- Invalid resource profiles
- Unauthorized Docker options
- Shell and argument injection resistance
- Output capture and truncation
- Ownership validation
- Structured failure handling
"""

from __future__ import annotations

import pytest
from unittest.mock import MagicMock, patch

from vishwakarma.sandbox.models import (
    SandboxConfig,
    ExecutionRequest,
    OutputCapture,
    OutputLimitExceeded,
    ArtifactChunk,
)
from vishwakarma.sandbox.exceptions import (
    SandboxError,
    ConfigurationValidationError,
    BackendUnavailableError,
    SandboxCreationError,
    SandboxExecutionError,
    SandboxTimeoutError,
    SandboxCancellationError,
    SandboxDestructionError,
    ArtifactTransferError,
)
from vishwakarma.sandbox.profiles import (
    ResourceProfile,
    ProfileName,
    PROFILES,
    get_profile,
    check_aggregate_admission,
    AGGREGATE_WORKLOAD_MEMORY_BUDGET_MB,
)
from vishwakarma.sandbox.docker_backend import (
    DockerSandboxBackend,
    _validate_image_name,
    _validate_identifier,
    _validate_env_key,
    _validate_artifact_path,
    _PROHIBITED_FLAGS,
)
from vishwakarma.sandbox.interfaces import (
    ExecutionSandbox,
    SandboxHandle,
    ExecutionStatus,
    SandboxCapabilities,
)


# ─── Profile Tests ──────────────────────────────────────────────


class TestResourceProfiles:
    """Tests for resource profile definitions and validation."""

    def test_conservative_profile(self):
        p = PROFILES[ProfileName.CONSERVATIVE]
        assert p.cpu_count == 0.5
        assert p.memory_mb == 768
        assert p.workspace_tmpfs_mb == 256
        assert p.tmp_tmpfs_mb == 64
        assert p.pids_limit == 64
        assert p.timeout_seconds == 300
        assert p.max_concurrent == 2
        assert not p.exclusive

    def test_standard_profile(self):
        p = PROFILES[ProfileName.STANDARD]
        assert p.cpu_count == 1.0
        assert p.memory_mb == 3072
        assert p.workspace_tmpfs_mb == 1024
        assert p.tmp_tmpfs_mb == 256
        assert p.pids_limit == 128
        assert p.timeout_seconds == 900
        assert p.max_concurrent == 1
        assert not p.exclusive

    def test_extended_profile(self):
        p = PROFILES[ProfileName.EXTENDED]
        assert p.cpu_count == 2.0
        assert p.memory_mb == 5120
        assert p.workspace_tmpfs_mb == 2048
        assert p.tmp_tmpfs_mb == 512
        assert p.pids_limit == 256
        assert p.timeout_seconds == 1800
        assert p.max_concurrent == 1
        assert p.exclusive

    def test_memory_docker_format(self):
        p = PROFILES[ProfileName.CONSERVATIVE]
        assert p.memory_docker == "768m"
        p2 = PROFILES[ProfileName.STANDARD]
        assert p2.memory_docker == "3g"
        p3 = PROFILES[ProfileName.EXTENDED]
        assert p3.memory_docker == "5g"

    def test_memory_bytes(self):
        p = PROFILES[ProfileName.CONSERVATIVE]
        assert p.memory_bytes == 768 * 1024 * 1024

    def test_get_profile_unknown(self):
        with pytest.raises(ConfigurationValidationError):
            get_profile("nonexistent")

    def test_get_profile_valid(self):
        p = get_profile("conservative")
        assert p.name == "conservative"

    def test_aggregate_admission_two_conservative(self):
        """Two conservative profiles (1.5GB) should fit in 5GB budget."""
        profiles = [PROFILES[ProfileName.CONSERVATIVE]] * 2
        assert check_aggregate_admission(profiles)

    def test_aggregate_admission_two_standard_rejected(self):
        """Two standard profiles (6GB) should exceed 5GB budget."""
        profiles = [PROFILES[ProfileName.STANDARD]] * 2
        assert not check_aggregate_admission(profiles)

    def test_aggregate_admission_one_extended(self):
        """One extended profile (5GB) should fit exactly at budget."""
        profiles = [PROFILES[ProfileName.EXTENDED]]
        assert check_aggregate_admission(profiles)

    def test_aggregate_budget_is_5gb(self):
        assert AGGREGATE_WORKLOAD_MEMORY_BUDGET_MB == 5120


# ─── Configuration Validation Tests ─────────────────────────────


class TestSandboxConfigValidation:
    """Tests for SandboxConfig validation."""

    def test_valid_config(self):
        config = SandboxConfig(
            profile_name="conservative",
            image="python:3.12-slim",
            task_id="task-001",
        )
        config.validate()  # Should not raise

    def test_missing_profile(self):
        config = SandboxConfig(
            profile_name="",
            image="python:3.12-slim",
            task_id="task-001",
        )
        with pytest.raises(ConfigurationValidationError) as exc_info:
            config.validate()
        assert exc_info.value.field == "profile_name"

    def test_missing_image(self):
        config = SandboxConfig(
            profile_name="conservative",
            image="",
            task_id="task-001",
        )
        with pytest.raises(ConfigurationValidationError) as exc_info:
            config.validate()
        assert exc_info.value.field == "image"

    def test_missing_task_id(self):
        config = SandboxConfig(
            profile_name="conservative",
            image="python:3.12-slim",
            task_id="",
        )
        with pytest.raises(ConfigurationValidationError) as exc_info:
            config.validate()
        assert exc_info.value.field == "task_id"

    def test_frozen(self):
        config = SandboxConfig(
            profile_name="conservative",
            image="python:3.12-slim",
            task_id="task-001",
        )
        with pytest.raises(AttributeError):
            config.profile_name = "standard"


class TestExecutionRequestValidation:
    """Tests for ExecutionRequest validation."""

    def test_valid_request(self):
        req = ExecutionRequest(
            command=("python", "-c", "print('hello')"),
        )
        req.validate()

    def test_empty_command(self):
        req = ExecutionRequest(command=())
        with pytest.raises(ConfigurationValidationError):
            req.validate()

    def test_non_string_command_arg(self):
        req = ExecutionRequest(command=("python", 123))
        with pytest.raises(ConfigurationValidationError):
            req.validate()

    def test_non_tuple_command(self):
        req = ExecutionRequest(command=["python", "-c"])  # type: ignore
        with pytest.raises(ConfigurationValidationError):
            req.validate()

    def test_negative_timeout(self):
        req = ExecutionRequest(
            command=("python",),
            timeout_seconds=-1,
        )
        with pytest.raises(ConfigurationValidationError):
            req.validate()

    def test_zero_max_stdout(self):
        req = ExecutionRequest(
            command=("python",),
            max_stdout_bytes=0,
        )
        with pytest.raises(ConfigurationValidationError):
            req.validate()

    def test_env_with_equals_in_key(self):
        req = ExecutionRequest(
            command=("python",),
            env=(("KEY=BAD", "value"),),
        )
        with pytest.raises(ConfigurationValidationError):
            req.validate()

    def test_frozen(self):
        req = ExecutionRequest(command=("python",))
        with pytest.raises(AttributeError):
            req.command = ("node",)


# ─── Image Name Validation ──────────────────────────────────────


class TestImageValidation:
    """Tests for Docker image name validation."""

    @pytest.mark.parametrize("image", [
        "python:3.12-slim",
        "alpine:3.21",
        "node:22-slim",
        "registry.example.com/my/image:v1",
        "ubuntu@sha256:abc123",
    ])
    def test_valid_image_names(self, image):
        _validate_image_name(image)  # Should not raise

    @pytest.mark.parametrize("image", [
        "python;rm -rf /",
        "alpine && echo hacked",
        "image|cat",
        "image$(whoami)",
        "image`whoami`",
        "image\nmalicious",
        "",
        " image",
    ])
    def test_invalid_image_names(self, image):
        with pytest.raises(ConfigurationValidationError):
            _validate_image_name(image)


# ─── Identifier Validation ──────────────────────────────────────


class TestIdentifierValidation:
    """Tests for task_id and identifier validation."""

    @pytest.mark.parametrize("ident", [
        "task-001",
        "task_abc",
        "TASK123",
    ])
    def test_valid_identifiers(self, ident):
        _validate_identifier(ident, "task_id")

    @pytest.mark.parametrize("ident", [
        "task;rm",
        "task$(whoami)",
        "task `whoami`",
        "task|cat",
        "task&echo",
        "",
    ])
    def test_invalid_identifiers(self, ident):
        with pytest.raises(ConfigurationValidationError):
            _validate_identifier(ident, "task_id")


# ─── Env Key Validation ─────────────────────────────────────────


class TestEnvKeyValidation:
    """Tests for environment variable key validation."""

    def test_valid_keys(self):
        _validate_env_key("PATH")
        _validate_env_key("MY_VAR")
        _validate_env_key("API_KEY_2")

    @pytest.mark.parametrize("key", [
        "lowercase",
        "KEY-WITH-DASH",
        "KEY=VALUE",
        "key.with.dot",
        "",
        "1KEY",
    ])
    def test_invalid_keys(self, key):
        with pytest.raises(ConfigurationValidationError):
            _validate_env_key(key)


# ─── Artifact Path Validation ───────────────────────────────────


class TestArtifactPathValidation:
    """Tests for artifact path validation."""

    @pytest.mark.parametrize("path", [
        "output.txt",
        "results/test.json",
        "/workspace/output.txt",
        "/workspace/sub/deep.json",
    ])
    def test_valid_paths(self, path):
        _validate_artifact_path(path)

    @pytest.mark.parametrize("path", [
        "../../../etc/passwd",
        "/workspace/../../../etc/passwd",
        "/etc/passwd",
        "/root/.ssh/id_rsa",
        "output;rm -rf /",
        "output|cat",
        "output$(whoami)",
        "",
    ])
    def test_invalid_paths(self, path):
        with pytest.raises(ConfigurationValidationError):
            _validate_artifact_path(path)


# ─── Prohibited Flags ───────────────────────────────────────────


class TestProhibitedFlags:
    """Tests that prohibited Docker flags are rejected."""

    def test_privileged_flag_prohibited(self):
        assert "--privileged" in _PROHIBITED_FLAGS

    def test_host_pid_prohibited(self):
        assert "--pid=host" in _PROHIBITED_FLAGS

    def test_cap_add_prohibited(self):
        assert "--cap-add" in _PROHIBITED_FLAGS

    def test_volume_prohibited(self):
        assert "-v" in _PROHIBITED_FLAGS
        assert "--volume" in _PROHIBITED_FLAGS

    def test_device_prohibited(self):
        assert "--device" in _PROHIBITED_FLAGS

    def test_seccomp_unconfined_prohibited(self):
        assert "--security-opt=seccomp:unconfined" in _PROHIBITED_FLAGS

    def test_command_with_prohibited_flag_rejected(self):
        """An agent command containing a prohibited Docker flag must be rejected."""
        from vishwakarma.sandbox.docker_backend import DockerSandboxBackend
        req = ExecutionRequest(
            command=("--privileged", "python"),
        )
        with pytest.raises(ConfigurationValidationError):
            DockerSandboxBackend._validate_request(req)


# ─── Output Capture Tests ───────────────────────────────────────


class TestOutputCapture:
    """Tests for output capture and truncation."""

    def test_output_capture_no_truncation(self):
        capture = OutputCapture(
            stdout=b"hello",
            stderr=b"world",
        )
        assert capture.stdout == b"hello"
        assert capture.stderr == b"world"
        assert not capture.limit_exceeded.stdout_truncated
        assert not capture.limit_exceeded.stderr_truncated

    def test_output_capture_with_truncation(self):
        limit = OutputLimitExceeded(
            stdout_truncated=True,
            stderr_truncated=False,
            stdout_original_bytes=15_000_000,
            stderr_original_bytes=5000,
        )
        capture = OutputCapture(
            stdout=b"truncated...",
            stderr=b"full output",
            limit_exceeded=limit,
        )
        assert capture.limit_exceeded.stdout_truncated
        assert not capture.limit_exceeded.stderr_truncated
        assert capture.limit_exceeded.stdout_original_bytes == 15_000_000

    def test_default_output_limits_10mb(self):
        """Default max_stdout and max_stderr should be 10 MB."""
        req = ExecutionRequest(command=("python",))
        assert req.max_stdout_bytes == 10_000_000
        assert req.max_stderr_bytes == 10_000_000


# ─── Bounded Output Capture Tests ───────────────────────────────


class TestBoundedOutputCapture:
    """Tests for the BoundedOutputCapture streaming implementation."""

    def test_capture_small_output(self):
        from vishwakarma.sandbox.output import BoundedOutputCapture
        import subprocess

        proc = subprocess.Popen(
            ["python", "-c", "print('hello'); import sys; sys.stderr.write('err')"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        capture = BoundedOutputCapture.capture(proc, 10_000_000, 10_000_000)
        assert b"hello" in capture.stdout
        assert b"err" in capture.stderr
        assert not capture.limit_exceeded.stdout_truncated

    def test_capture_truncation(self):
        from vishwakarma.sandbox.output import BoundedOutputCapture
        import subprocess

        # Generate 1MB of output, capture only 100KB
        proc = subprocess.Popen(
            ["python", "-c", "import sys; sys.stdout.write('x' * 1000000)"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        capture = BoundedOutputCapture.capture(proc, 100_000, 100_000)
        assert len(capture.stdout) == 100_000
        assert capture.limit_exceeded.stdout_truncated
        assert capture.limit_exceeded.stdout_original_bytes >= 1_000_000

    def test_capture_no_deadlock_on_large_stderr(self):
        from vishwakarma.sandbox.output import BoundedOutputCapture
        import subprocess

        # Large stderr with small max — should not deadlock
        proc = subprocess.Popen(
            ["python", "-c", "import sys; sys.stderr.write('y' * 500000); print('done')"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        capture = BoundedOutputCapture.capture(proc, 10_000_000, 100_000)
        assert b"done" in capture.stdout
        assert capture.limit_exceeded.stderr_truncated


# ─── Sandbox Handle Tests ───────────────────────────────────────


class TestSandboxHandle:
    """Tests for SandboxHandle immutability."""

    def test_handle_is_frozen(self):
        handle = SandboxHandle(
            sandbox_id="abc123",
            task_id="task-001",
            created_at="2026-12-15T00:00:00Z",
            expires_at="2026-12-15T00:05:00Z",
        )
        with pytest.raises(AttributeError):
            handle.sandbox_id = "different"

    def test_handle_fields(self):
        handle = SandboxHandle(
            sandbox_id="abc123",
            task_id="task-001",
            created_at="2026-12-15T00:00:00Z",
            expires_at="2026-12-15T00:05:00Z",
        )
        assert handle.sandbox_id == "abc123"
        assert handle.task_id == "task-001"


# ─── ExecutionSandbox Protocol Tests ────────────────────────────


class TestExecutionSandboxProtocol:
    """Tests that the protocol is runtime-checkable."""

    def test_docker_backend_satisfies_protocol(self):
        """DockerSandboxBackend should satisfy the ExecutionSandbox protocol."""
        from vishwakarma.sandbox.docker_backend import DockerSandboxBackend
        backend = DockerSandboxBackend()
        assert isinstance(backend, ExecutionSandbox)

    def test_protocol_has_required_methods(self):
        """Verify the protocol defines all required methods."""
        required = [
            "discover_capabilities",
            "create_sandbox",
            "execute",
            "inspect",
            "get_resource_usage",
            "cancel",
            "stream_artifact",
            "destroy",
        ]
        for method in required:
            assert hasattr(ExecutionSandbox, method)


# ─── Docker Backend Unit Tests (mocked) ─────────────────────────


class TestDockerBackendMocked:
    """Tests for DockerSandboxBackend with mocked adapter."""

    def _create_backend_with_mock(self):
        adapter = MagicMock()
        adapter.verify_backend.return_value = True
        adapter.distribution = "Ubuntu-24.04"
        adapter.docker_socket = "unix:///run/user/1000/docker.sock"

        probe = MagicMock()
        probe.probe.return_value = SandboxCapabilities(
            backend_name="rootless-docker-wsl2",
            backend_version="29.10.2",
            docker_version="29.10.2",
            rootless=True,
            cgroup_version=2,
            available_profiles=("conservative", "standard", "extended"),
            supports_artifact_streaming=True,
            supports_resource_limits=True,
            supports_network_isolation=True,
            supports_read_only_rootfs=True,
            docker_socket="unix:///run/user/1000/docker.sock",
            distribution="Ubuntu-24.04",
        )
        probe.verify_image.return_value = True

        backend = DockerSandboxBackend(adapter=adapter, probe=probe)
        return backend, adapter, probe

    def test_create_sandbox_success(self):
        backend, adapter, probe = self._create_backend_with_mock()
        config = SandboxConfig(
            profile_name="conservative",
            image="python:3.12-slim",
            task_id="task-001",
        )
        handle = backend.create_sandbox(config)
        assert handle.sandbox_id
        assert handle.task_id == "task-001"
        assert handle.created_at
        assert handle.expires_at

    def test_create_sandbox_image_not_available(self):
        backend, adapter, probe = self._create_backend_with_mock()
        probe.verify_image.return_value = False
        config = SandboxConfig(
            profile_name="conservative",
            image="nonexistent:latest",
            task_id="task-001",
        )
        with pytest.raises(SandboxCreationError):
            backend.create_sandbox(config)

    def test_create_sandbox_invalid_profile(self):
        backend, adapter, probe = self._create_backend_with_mock()
        config = SandboxConfig(
            profile_name="nonexistent",
            image="python:3.12-slim",
            task_id="task-001",
        )
        with pytest.raises(ConfigurationValidationError):
            backend.create_sandbox(config)

    def test_create_sandbox_invalid_image(self):
        backend, adapter, probe = self._create_backend_with_mock()
        config = SandboxConfig(
            profile_name="conservative",
            image="python;rm -rf /",
            task_id="task-001",
        )
        with pytest.raises(ConfigurationValidationError):
            backend.create_sandbox(config)

    def test_execute_unknown_sandbox(self):
        backend, adapter, probe = self._create_backend_with_mock()
        handle = SandboxHandle(
            sandbox_id="nonexistent",
            task_id="task-001",
            created_at="2026-12-15T00:00:00Z",
            expires_at="2026-12-15T00:05:00Z",
        )
        req = ExecutionRequest(command=("python", "-c", "print('hi')"))
        with pytest.raises(SandboxExecutionError):
            backend.execute(handle, req)

    def test_destroy_idempotent(self):
        backend, adapter, probe = self._create_backend_with_mock()
        config = SandboxConfig(
            profile_name="conservative",
            image="python:3.12-slim",
            task_id="task-001",
        )
        handle = backend.create_sandbox(config)
        backend.destroy(handle)
        # Should not raise on second call
        backend.destroy(handle)

    def test_destroy_uses_targeted_cleanup(self):
        """Destroy must use kill+rm by name, not global prune."""
        backend, adapter, probe = self._create_backend_with_mock()
        config = SandboxConfig(
            profile_name="conservative",
            image="python:3.12-slim",
            task_id="task-001",
        )
        handle = backend.create_sandbox(config)
        backend.destroy(handle)
        # Verify kill was called
        adapter.kill_container.assert_called()
        adapter.remove_container.assert_called()

    def test_cancel_calls_kill(self):
        backend, adapter, probe = self._create_backend_with_mock()
        config = SandboxConfig(
            profile_name="conservative",
            image="python:3.12-slim",
            task_id="task-001",
        )
        handle = backend.create_sandbox(config)
        backend.cancel(handle)
        adapter.kill_container.assert_called()

    def test_discover_capabilities_caches(self):
        backend, adapter, probe = self._create_backend_with_mock()
        caps1 = backend.discover_capabilities()
        caps2 = backend.discover_capabilities()
        assert caps1 is caps2  # Cached

    def test_discover_capabilities_fails_closed_on_non_rootless(self):
        adapter = MagicMock()
        probe = MagicMock()
        probe.probe.side_effect = BackendUnavailableError("Not rootless")
        backend = DockerSandboxBackend(adapter=adapter, probe=probe)
        with pytest.raises(BackendUnavailableError):
            backend.discover_capabilities()


# ─── WSL Adapter Tests (mocked) ─────────────────────────────────


class TestWslDockerAdapter:
    """Tests for WslDockerAdapter command construction."""

    def test_build_wsl_cmd_uses_exec_not_bash(self):
        from vishwakarma.sandbox.wsl_adapter import WslDockerAdapter
        adapter = WslDockerAdapter()
        cmd = adapter._build_wsl_cmd(["info"])
        assert "--exec" in cmd
        assert "bash" not in cmd
        assert "-c" not in cmd

    def test_build_wsl_cmd_sets_docker_host(self):
        from vishwakarma.sandbox.wsl_adapter import WslDockerAdapter
        adapter = WslDockerAdapter()
        cmd = adapter._build_wsl_cmd(["info"])
        assert any("DOCKER_HOST=unix:///run/user/1000/docker.sock" in arg for arg in cmd)

    def test_build_wsl_cmd_fixed_distribution(self):
        from vishwakarma.sandbox.wsl_adapter import WslDockerAdapter
        adapter = WslDockerAdapter()
        cmd = adapter._build_wsl_cmd(["info"])
        assert "Ubuntu-24.04" in cmd

    def test_build_wsl_cmd_fixed_user(self):
        from vishwakarma.sandbox.wsl_adapter import WslDockerAdapter
        adapter = WslDockerAdapter()
        cmd = adapter._build_wsl_cmd(["info"])
        assert "vishwakarma" in cmd

    def test_no_shell_true(self):
        """Verify the adapter never uses shell=True."""
        import inspect
        from vishwakarma.sandbox.wsl_adapter import WslDockerAdapter
        source = inspect.getsource(WslDockerAdapter)
        assert "shell=True" not in source
        assert "shell= True" not in source


# ─── Exception Hierarchy Tests ──────────────────────────────────


class TestExceptionHierarchy:
    """Tests for exception hierarchy and sanitization."""

    def test_all_exceptions_inherit_sandbox_error(self):
        for exc_class in [
            SandboxCreationError,
            SandboxExecutionError,
            SandboxTimeoutError,
            SandboxCancellationError,
            SandboxDestructionError,
            BackendUnavailableError,
            ConfigurationValidationError,
            ArtifactTransferError,
        ]:
            assert issubclass(exc_class, SandboxError)

    def test_creation_error_carries_sandbox_id(self):
        err = SandboxCreationError("fail", sandbox_id="abc")
        assert err.sandbox_id == "abc"

    def test_execution_error_carries_exit_code(self):
        err = SandboxExecutionError("fail", exit_code=137)
        assert err.exit_code == 137

    def test_timeout_error_carries_timeout(self):
        err = SandboxTimeoutError("fail", timeout_seconds=30.0)
        assert err.timeout_seconds == 30.0

    def test_config_error_carries_field(self):
        err = ConfigurationValidationError("fail", field="image")
        assert err.field == "image"

    def test_artifact_error_carries_path(self):
        err = ArtifactTransferError("fail", artifact_path="/workspace/out.txt")
        assert err.artifact_path == "/workspace/out.txt"
