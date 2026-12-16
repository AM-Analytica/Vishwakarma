"""Runtime capability discovery for the Docker execution backend.

Probes the WSL2 Docker environment to verify that mandatory controls
are available before any sandbox is created. Fails closed if the
backend is unavailable or insufficient.
"""

from __future__ import annotations

import subprocess
from typing import Optional

from .interfaces import SandboxCapabilities
from .exceptions import BackendUnavailableError
from .profiles import PROFILES, ProfileName


class DockerCapabilityProbe:
    """Probe the WSL2 Docker backend for capabilities.

    Uses wsl.exe --exec to run docker info and inspect commands.
    No shell interpolation — all arguments are passed as argv.
    """

    def __init__(
        self,
        wsl_executable: str = "wsl.exe",
        distribution: str = "Ubuntu-24.04",
        user: str = "vishwakarma",
        docker_socket: str = "unix:///run/user/1000/docker.sock",
        docker_executable: str = "/usr/bin/docker",
        env_executable: str = "/usr/bin/env",
    ):
        self._wsl = wsl_executable
        self._distro = distribution
        self._user = user
        self._socket = docker_socket
        self._docker = docker_executable
        self._env = env_executable

    def _build_wsl_cmd(self, docker_args: list[str]) -> list[str]:
        """Build a wsl.exe --exec command for Docker."""
        return [
            self._wsl,
            "-d", self._distro,
            "-u", self._user,
            "--exec",
            self._env,
            f"DOCKER_HOST={self._socket}",
            self._docker,
        ] + docker_args

    def _run_docker(self, docker_args: list[str], timeout: float = 15) -> tuple[int, str, str]:
        """Run a Docker command via wsl.exe --exec.

        Returns (exit_code, stdout, stderr).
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
            return 124, "", "Timeout probing Docker backend"
        except FileNotFoundError:
            return 127, "", f"WSL executable not found: {self._wsl}"

    def probe(self) -> SandboxCapabilities:
        """Probe the Docker backend and return capabilities.

        Raises:
            BackendUnavailableError: If Docker is not reachable.
        """
        # Check Docker server
        exit_code, stdout, stderr = self._run_docker(["info", "--format", "{{json .}}"])
        if exit_code != 0:
            raise BackendUnavailableError(
                f"Docker backend unavailable (exit {exit_code}): {stderr.strip()}"
            )

        # Parse docker info
        import json
        try:
            info = json.loads(stdout)
        except json.JSONDecodeError:
            raise BackendUnavailableError(
                "Could not parse Docker info response"
            )

        docker_version = info.get("ServerVersion")
        # Rootless mode is indicated by 'name=rootless' in SecurityOptions,
        # not by a 'Rootless' field in the JSON output.
        security_options = info.get("SecurityOptions", [])
        rootless = any("rootless" in opt for opt in security_options)
        # Also check DockerRootDir — rootless uses a user home directory path
        docker_root = info.get("DockerRootDir", "")
        if not rootless and docker_root and "/home/" in docker_root:
            rootless = True
        cgroup_version = info.get("CgroupVersion", "2")
        try:
            cgroup_version_int = int(cgroup_version)
        except (ValueError, TypeError):
            cgroup_version_int = 2

        # Verify rootless mode
        if not rootless:
            raise BackendUnavailableError(
                "Docker is not running in rootless mode — refusing to use rootful Docker"
            )

        # Verify cgroup v2
        if cgroup_version_int != 2:
            raise BackendUnavailableError(
                f"Cgroup v{cgroup_version_int} is not supported — requires cgroup v2"
            )

        return SandboxCapabilities(
            backend_name="rootless-docker-wsl2",
            backend_version=docker_version or "unknown",
            docker_version=docker_version,
            rootless=True,
            cgroup_version=cgroup_version_int,
            available_profiles=tuple(PROFILES.keys()),
            supports_artifact_streaming=True,
            supports_resource_limits=True,
            supports_network_isolation=True,
            supports_read_only_rootfs=True,
            docker_socket=self._socket,
            distribution=self._distro,
        )

    def verify_image(self, image: str) -> bool:
        """Verify that an image is available locally.

        Args:
            image: Image name (e.g., 'python:3.12-slim').

        Returns:
            True if the image is available.
        """
        exit_code, _, _ = self._run_docker(["image", "inspect", image])
        return exit_code == 0

    def get_image_digest(self, image: str) -> Optional[str]:
        """Get the repo digest of an image.

        Args:
            image: Image name.

        Returns:
            The digest string, or None if not available.
        """
        exit_code, stdout, _ = self._run_docker(
            ["image", "inspect", image, "--format", "{{json .RepoDigests}}"]
        )
        if exit_code != 0:
            return None
        import json
        try:
            digests = json.loads(stdout)
            if digests:
                return digests[0]
        except json.JSONDecodeError:
            pass
        return None
