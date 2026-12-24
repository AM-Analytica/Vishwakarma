"""WSL2 Docker adapter — direct argv execution via wsl.exe --exec.

Security properties:
- Fixed distribution and trusted Linux user (no agent control).
- Explicit Docker socket selection via /usr/bin/env.
- No host shell interpolation (wsl.exe --exec, not bash -c).
- No shell=True. No shlex.join for Docker arguments.
- No agent-controlled Docker runtime arguments.
- Reliable exit-code propagation.
- Bounded streaming output capture.
- Timeout and cancellation.
- Structured error reporting.

Why --exec instead of bash -c:
  wsl.exe --exec executes the specified binary directly, passing arguments
  as an argv array — no shell parsing, no interpolation. This means
  wsl.exe --exec /bin/echo "arg; rm -rf /" prints the literal string
  without executing rm.

  With bash -c, shell metacharacters could be interpreted. While shlex.join
  provides escaping, --exec eliminates the shell entirely.

Killing wsl.exe does NOT kill the container. The adapter verifies actual
container termination independently via docker inspect.
"""

from __future__ import annotations

import subprocess
import time
from typing import Optional

from .exceptions import (
    BackendUnavailableError,
    SandboxExecutionError,
    SandboxTimeoutError,
)
from .output import BoundedOutputCapture
from .models import OutputCapture


class WslDockerAdapter:
    """Trusted adapter between Windows control plane and WSL2 Docker.

    This class is not agent-facing. It is used by DockerSandboxBackend
    to construct and execute Docker commands via wsl.exe --exec.
    """

    def __init__(
        self,
        distribution: str = "Ubuntu-24.04",
        user: str = "vishwakarma",
        docker_socket: str = "unix:///run/user/1000/docker.sock",
        wsl_executable: str = "wsl.exe",
        docker_executable: str = "/usr/bin/docker",
        env_executable: str = "/usr/bin/env",
    ):
        self._distribution = distribution
        self._user = user
        self._socket = docker_socket
        self._wsl = wsl_executable
        self._docker = docker_executable
        self._env = env_executable

    @property
    def distribution(self) -> str:
        return self._distribution

    @property
    def docker_socket(self) -> str:
        return self._socket

    def _build_wsl_cmd(self, docker_args: list[str]) -> list[str]:
        """Build a wsl.exe --exec command for Docker.

        Uses /usr/bin/env to set DOCKER_HOST without a shell:
          wsl.exe -d Ubuntu-24.04 -u vishwakarma --exec
            /usr/bin/env DOCKER_HOST=unix:///run/user/1000/docker.sock
            /usr/bin/docker <args...>

        This ensures the Docker socket is explicitly selected and cannot
        be silently redirected by host environment configuration.
        """
        return [
            self._wsl,
            "-d", self._distribution,
            "-u", self._user,
            "--exec",
            self._env,
            f"DOCKER_HOST={self._socket}",
            self._docker,
        ] + docker_args

    def run_docker(
        self,
        docker_args: list[str],
        timeout: float = 30,
    ) -> tuple[int, str, str]:
        """Run a Docker command via wsl.exe --exec.

        Returns (exit_code, stdout, stderr).

        This is for short Docker management commands (inspect, kill, rm, etc.).
        For workload execution with bounded output, use run_workload().
        """
        cmd = self._build_wsl_cmd(docker_args)
        try:
            result = subprocess.run(
                cmd,
                capture_output=True,
                timeout=timeout,
            )
            return (
                result.returncode,
                result.stdout.decode("utf-8", errors="replace"),
                result.stderr.decode("utf-8", errors="replace"),
            )
        except subprocess.TimeoutExpired:
            return 124, "", f"Timeout after {timeout}s"
        except FileNotFoundError:
            return 127, "", f"WSL executable not found: {self._wsl}"

    def run_workload(
        self,
        docker_args: list[str],
        timeout: float,
        max_stdout_bytes: int,
        max_stderr_bytes: int,
    ) -> tuple[int, OutputCapture]:
        """Run a Docker workload with bounded streaming output capture.

        Uses Popen + BoundedOutputCapture for concurrent stdout/stderr
        draining. Timeout is enforced via process.wait(timeout=).

        On timeout, the caller is responsible for killing the container
        (via kill_container). This method returns exit_code=124.

        Returns:
            (exit_code, OutputCapture)
        """
        return self._run_with_bounded_output(
            docker_args, timeout, max_stdout_bytes, max_stderr_bytes
        )

    def start_container(self, docker_args: list[str], timeout: float = 30) -> tuple[int, str, str]:
        """Start a detached container (docker run -d).

        Returns (exit_code, container_id_stdout, stderr).
        """
        return self.run_docker(docker_args, timeout=timeout)

    def exec_workload(
        self,
        container_name: str,
        command: list[str],
        timeout: float,
        max_stdout_bytes: int,
        max_stderr_bytes: int,
        env: tuple[tuple[str, str], ...] = (),
    ) -> tuple[int, OutputCapture]:
        """Execute a command in a running container with bounded output.

        Uses docker exec — no shell interpolation. The command is passed
        as an argv list. Structural separation is ensured by:
        - Docker exec treats everything after the container name as the
          command (not as exec options)
        - The adapter constructs the full argv — agents never control
          Docker exec options
        - wsl.exe --exec passes the argv directly (no shell)
        - The image, mounts, and security config were set at container
          creation time and cannot be changed via exec

        Returns:
            (exit_code, OutputCapture)
        """
        docker_args = ["exec", "--user", "1000:1000", "--workdir", "/workspace"]
        for key, value in env:
            docker_args.extend(["--env", f"{key}={value}"])
        docker_args.append(container_name)
        docker_args.extend(command)
        return self._run_with_bounded_output(
            docker_args, timeout, max_stdout_bytes, max_stderr_bytes
        )

    def _run_with_bounded_output(
        self,
        docker_args: list[str],
        timeout: float,
        max_stdout_bytes: int,
        max_stderr_bytes: int,
    ) -> tuple[int, OutputCapture]:
        """Internal: run a Docker command with bounded streaming output."""
        cmd = self._build_wsl_cmd(docker_args)
        try:
            process = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )
        except FileNotFoundError:
            return 127, OutputCapture(
                stdout=b"",
                stderr=f"WSL executable not found: {self._wsl}".encode(),
            )

        try:
            capture = BoundedOutputCapture.capture(
                process,
                max_stdout_bytes=max_stdout_bytes,
                max_stderr_bytes=max_stderr_bytes,
                timeout=timeout,
            )
            return process.returncode, capture
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
            return 124, OutputCapture(
                stdout=b"",
                stderr=f"Execution timed out after {timeout}s".encode(),
            )

    def kill_container(self, container_name: str) -> bool:
        """Kill a container by name.

        This is independent of the Windows adapter process — the Docker
        daemon kills the container regardless of whether wsl.exe is alive.

        Returns:
            True if the container was killed successfully.
        """
        if not container_name:
            return False
        exit_code, _, _ = self.run_docker(
            ["kill", container_name], timeout=15
        )
        return exit_code == 0

    def remove_container(self, container_name: str, force: bool = True) -> bool:
        """Remove a container by name.

        Returns:
            True if the container was removed successfully.
        """
        if not container_name:
            return False
        args = ["rm"]
        if force:
            args.append("-f")
        args.append(container_name)
        exit_code, _, _ = self.run_docker(args, timeout=15)
        return exit_code == 0

    def inspect_container(self, container_name: str) -> Optional[dict]:
        """Inspect a container and return its JSON representation.

        Returns:
            Parsed container info dict, or None if not found.
        """
        import json
        exit_code, stdout, _ = self.run_docker(
            ["inspect", container_name], timeout=15
        )
        if exit_code != 0:
            return None
        try:
            data = json.loads(stdout)
            if isinstance(data, list) and data:
                return data[0]
            return data
        except json.JSONDecodeError:
            return None

    def is_container_running(self, container_name: str) -> bool:
        """Check whether a container is currently running.

        Returns:
            True if the container exists and is running.
        """
        info = self.inspect_container(container_name)
        if info is None:
            return False
        state = info.get("State", {})
        return state.get("Running", False)

    def exec_in_container(
        self,
        container_name: str,
        command: list[str],
        timeout: float = 30,
    ) -> tuple[int, str, str]:
        """Execute a command inside a running container.

        Uses docker exec — no shell interpolation. The command is passed
        as an argv list.

        Returns:
            (exit_code, stdout, stderr)
        """
        docker_args = ["exec", container_name] + command
        return self.run_docker(docker_args, timeout=timeout)

    def transfer_archive(self, container: str, names: tuple[str, ...],
                         source: bytes | None, limit: int) -> bytes:
        """Run tar inside the existing container with bounded binary pipes."""
        from threading import Timer

        args = ["exec", "--user", "1000:1000"]
        if source is not None:
            args.append("-i")
        args.extend([container, "tar", "-C", "/workspace"])
        args.extend(["-xf", "-"] if source is not None else ["-cf", "-", "--", *names])
        with subprocess.Popen(
            self._build_wsl_cmd(args), stdin=subprocess.PIPE if source is not None else subprocess.DEVNULL,
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        ) as process:
            timeout = Timer(60, process.kill)
            timeout.start()
            try:
                if source is not None:
                    with process.stdin:
                        process.stdin.write(source)
                data = process.stdout.read(limit + 1)
                if len(data) > limit or process.wait() != 0:
                    raise ValueError("Archive transfer failed")
                return data
            finally:
                timeout.cancel()
                if process.poll() is None:
                    process.kill()

    def stream_from_container(
        self,
        container_name: str,
        path: str,
        timeout: float = 30,
        max_bytes: int = 100_000_000,
    ) -> tuple[int, bytes]:
        """Stream a file from a container via docker exec cat.

        Uses docker exec cat <path> — no docker cp (which doesn't work
        with tmpfs in rootless Docker). The path is validated by the
        caller before this method is called.

        Returns:
            (exit_code, data_bytes)
        """
        # Use Popen for streaming
        docker_args = ["exec", container_name, "cat", path]
        cmd = self._build_wsl_cmd(docker_args)
        try:
            process = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )
        except FileNotFoundError:
            return 127, b""

        chunks: list[bytes] = []
        total = 0
        try:
            while True:
                chunk = process.stdout.read(65536) if process.stdout else b""
                if not chunk:
                    break
                total += len(chunk)
                if total <= max_bytes:
                    chunks.append(chunk)
                # Continue reading to drain even if truncated
            process.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
            return 124, b""

        if total > max_bytes:
            return 1, b""
        return process.returncode, b"".join(chunks)

    def verify_backend(self) -> bool:
        """Verify that the Docker backend is reachable.

        Returns:
            True if Docker is reachable and responsive.
        """
        exit_code, _, _ = self.run_docker(["info", "--format", "{{.ServerVersion}}"])
        return exit_code == 0
