"""Control-plane Git delivery for reviewed, tested task worktrees.

This service deliberately lives outside Hanuman. It stages only an explicit
artifact list, asks Dharma before each Git/PR side effect, and preserves the
worktree when delivery fails.
"""

from __future__ import annotations

import subprocess
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Protocol

from ..dharma.interfaces import AuthorizationRequest, PolicyContext
from ..workspace import Workspace


class PullRequestClient(Protocol):
    def create(self, *, title: str, body: str, head: str, base: str) -> str: ...


class GhPullRequestClient:
    """Minimal GitHub CLI adapter; credentials remain in gh's auth store."""

    def __init__(self, runner: Callable[..., subprocess.CompletedProcess] | None = None, repository: str | None = None):
        self._run = runner or subprocess.run
        self._repository = repository

    def create(self, *, title: str, body: str, head: str, base: str) -> str:
        command = ["gh", "pr", "create"]
        if self._repository:
            command.extend(["--repo", self._repository])
        command.extend(["--title", title, "--body", body, "--head", head, "--base", base])
        result = self._run(
            command,
            capture_output=True, text=True, timeout=60,
        )
        if result.returncode != 0:
            raise RuntimeError(result.stderr.strip() or "gh pr create failed")
        urls = [word for word in result.stdout.split() if word.startswith("https://github.com/")]
        if urls:
            return urls[-1].rstrip(').,"')
        try:
            return json.loads(result.stdout)["url"]
        except (ValueError, KeyError) as exc:
            raise RuntimeError("gh pr create returned no URL") from exc


class GitleaksSecretScanner:
    """Run gitleaks against the staged index and fail closed if unavailable."""

    def __init__(self, executable: str = "gitleaks", runner: Callable[..., subprocess.CompletedProcess] | None = None):
        self._executable = executable
        self._run = runner or subprocess.run

    def __call__(self, root: Path, paths: tuple[str, ...]) -> None:
        try:
            result = self._run(
                [self._executable, "protect", "--staged", "--redact", "--no-banner"],
                cwd=str(root), capture_output=True, text=True, timeout=60,
            )
        except FileNotFoundError as exc:
            raise RuntimeError("secret scanner unavailable: gitleaks is required") from exc
        if result.returncode != 0:
            raise RuntimeError("secret scan failed; delivery stopped")


@dataclass(frozen=True)
class DeliveryResult:
    success: bool
    branch: str
    commit_sha: str = ""
    pr_url: str = ""
    test_results: str = ""
    status: str = "failed"
    error: str = ""
    preserved_workspace: str = ""
    details: dict[str, str] = field(default_factory=dict)


class GitDeliveryService:
    """Perform authorized commit, push and PR creation in a task worktree."""

    def __init__(
        self,
        *,
        gateway,
        context: PolicyContext,
        agent_id: str = "hanuman",
        git_runner: Callable[..., subprocess.CompletedProcess] | None = None,
        pr_client: PullRequestClient | None = None,
        secret_scanner: Callable[[Path, tuple[str, ...]], None] | None = None,
        remote: str = "origin",
    ):
        self._gateway = gateway
        self._context = context
        self._agent_id = agent_id
        self._run = git_runner or subprocess.run
        self._pr = pr_client
        self._scan = secret_scanner or GitleaksSecretScanner()
        self._remote = remote

    def deliver(
        self,
        workspace: Workspace,
        *,
        artifacts: tuple[str, ...],
        title: str,
        body: str = "",
        base: str = "main",
        test_results: str = "",
        approval_evidence=None,
    ) -> DeliveryResult:
        """Deliver explicit artifacts; failures leave the worktree untouched."""
        root = Path(workspace.path)
        try:
            self._validate(workspace, artifacts, base)
            self._authorize("git.commit", branch_name=workspace.branch)
            self._run_git(root, ["add", "--", *artifacts], check=True)
            staged = self._run_git(root, ["diff", "--cached", "--name-only"], check=True).stdout.splitlines()
            if set(staged) != set(artifacts):
                raise ValueError("staged paths differ from approved artifacts")
            self._scan(root, artifacts)
            self._run_git(root, ["diff", "--cached", "--quiet"], check=False)
            commit = self._run_git(
                root, ["commit", "-m", title], check=True,
            )

            sha = self._run_git(root, ["rev-parse", "HEAD"], check=True).stdout.strip()
            self._authorize("git.push", remote=self._remote, ref=workspace.branch, resource="feature_refs")
            self._run_git(root, ["push", self._remote, workspace.branch], check=True)
            self._authorize("pr.create", title=title, head=workspace.branch, base=base)
            if self._pr is None:
                raise RuntimeError("PR client is not configured")
            url = self._pr.create(title=title, body=body, head=workspace.branch, base=base)
            return DeliveryResult(True, workspace.branch, sha, url, test_results, "delivered", preserved_workspace=workspace.path)
        except Exception as exc:
            return DeliveryResult(
                False, workspace.branch, test_results=test_results,
                status="failed", error=f"{type(exc).__name__}: {exc}",
                preserved_workspace=workspace.path,
            )

    def deliver_from_workflow(self, state: dict, *, title: str = "feat: implement requirement", base: str = "main") -> DeliveryResult:
        """Deliver the approved artifacts recorded by Brahma's workflow state."""
        workspace_path = state.get("workspace", "")
        branch = state.get("branch", "")
        target_repo = state.get("target_repo", "")
        if not workspace_path or not branch or not target_repo:
            return DeliveryResult(False, branch, error="workflow state lacks trusted workspace identity", preserved_workspace=workspace_path)
        workspace = Workspace(workspace_path, branch, target_repo)
        return self.deliver(
            workspace, artifacts=tuple(state.get("artifacts", ())), title=title,
            base=base, test_results=state.get("test_results", ""),
        )

    def _validate(self, workspace: Workspace, artifacts: tuple[str, ...], base: str) -> None:
        if not artifacts:
            raise ValueError("no approved artifacts")
        if base == "main" or base.startswith("protected/"):
            pass
        if workspace.branch in {"main", "master"} or workspace.branch.startswith("protected/"):
            raise PermissionError("delivery to a protected branch is prohibited")
        for path in artifacts:
            p = Path(path)
            if p.is_absolute() or ".." in p.parts or path.startswith(".git"):
                raise ValueError(f"unsafe artifact path: {path}")
            if not (Path(workspace.path) / p).is_file():
                raise FileNotFoundError(path)

    def _authorize(self, action: str, **fields: str) -> None:
        known = {"remote", "ref", "command", "resource", "resource_path", "task_id", "workflow_id", "correlation_id"}
        direct = {key: value for key, value in fields.items() if key in known}
        extra = {key: value for key, value in fields.items() if key not in known}
        request = AuthorizationRequest(action=action, agent_id=self._agent_id, extra=extra, **direct)
        decision = self._gateway.authorize(request, self._context)
        if not decision.allowed:
            raise PermissionError(f"Dharma denied {action}: {decision.reason_code}")

    def _run_git(self, root: Path, args: list[str], *, check: bool):
        result = self._run(["git", *args], cwd=str(root), capture_output=True, text=True, timeout=30)
        if check and result.returncode != 0:
            raise RuntimeError(result.stderr.strip() or result.stdout.strip() or "git command failed")
        return result
