"""Git worktree workspace management for Vishwakarma.

Provides isolated workspaces for coding agents (like Hanuman) using
Git worktrees. Worktrees are separate working directories linked to
the same repository, allowing agents to operate on code without
touching Vishwakarma's own source.

A WorktreeManager:
1. Accepts an explicitly specified target Git repository path.
2. Rejects Vishwakarma's own repository and invalid repositories.
3. Creates a dedicated worktree and a unique task branch.
4. Provides the worktree path and branch name.
5. Preserves worktrees and partial changes on success or failure.
6. Supports explicit, safe cleanup that does not silently delete
   uncommitted changes.
7. Never modifies the target repository's main branch or pushes
   changes remotely.

This is an infrastructure component, not an agent. It has no LLM,
no agent execution lifecycle, and no autonomous decision-making.
"""

from dataclasses import dataclass
from pathlib import Path
import os
import subprocess
import uuid


# Path to Vishwakarma's own repository root (for self-rejection)
# workspace.py is at src/vishwakarma/workspace.py — 3 parents up = repo root
_VISHWAKARMA_ROOT = Path(__file__).resolve().parent.parent.parent


@dataclass(frozen=True)
class Workspace:
    """An isolated Git worktree workspace.

    Attributes:
        path: Absolute path to the worktree directory.
        branch: Name of the task branch created for this worktree.
        target_repo: Path to the target Git repository this worktree was created from.
    """

    path: str
    branch: str
    target_repo: str


class WorktreeManager:
    """Manages Git worktree-based isolated workspaces.

    Creates worktrees from a target Git repository. Each worktree gets
    a unique task branch. Worktrees are preserved after creation —
    cleanup is explicit and safe (refuses to delete if uncommitted
    changes exist unless forced).

    The manager never:
    - Modifies the target repository's main branch.
    - Pushes changes to any remote.
    - Silently deletes uncommitted changes.
    - Creates worktrees in Vishwakarma's own repository.

    Args:
        target_repo: Path to the target Git repository.
        base_dir: Optional base directory for worktrees. Defaults to
            the system temp directory.

    Raises:
        InvalidTargetRepositoryError: If the target is not a valid Git repo,
            is Vishwakarma's own repo, or is already a worktree.
    """

    def __init__(self, target_repo: str | Path, base_dir: str | Path | None = None):
        target = Path(target_repo).resolve()

        # Reject Vishwakarma's own repository
        if target == _VISHWAKARMA_ROOT:
            raise InvalidTargetRepositoryError(
                "Target repository cannot be Vishwakarma's own repository"
            )

        # Reject if not a directory
        if not target.is_dir():
            raise InvalidTargetRepositoryError(
                f"Target path is not a directory: {target}"
            )

        # Reject if not a Git repository (check for .git)
        git_dir = target / ".git"
        if not git_dir.exists():
            raise InvalidTargetRepositoryError(
                f"Target path is not a Git repository (no .git found): {target}"
            )

        # Reject if it's already a worktree (worktrees have a .git file, not dir)
        if git_dir.is_file():
            raise InvalidTargetRepositoryError(
                f"Target appears to be a Git worktree, not a main repository: {target}"
            )

        self._target_repo = str(target)
        self._base_dir = Path(base_dir) if base_dir else None

    def _get_base_dir(self) -> Path:
        """Resolve the base directory for worktree creation."""
        if self._base_dir:
            base = self._base_dir
        else:
            # Use a vishwakarma-specific subdirectory in the system temp
            import tempfile
            base = Path(tempfile.gettempdir()) / "vishwakarma-worktrees"
        base.mkdir(parents=True, exist_ok=True)
        return base

    def _run_git(self, args: list[str], cwd: str | None = None) -> subprocess.CompletedProcess:
        """Run a git command and return the result."""
        return subprocess.run(
            ["git"] + args,
            capture_output=True,
            text=True,
            cwd=cwd or self._target_repo,
            timeout=30,
        )

    def create(self, branch_prefix: str = "task") -> Workspace:
        """Create an isolated worktree with a unique task branch.

        Creates a new branch from the target repository's current HEAD
        and a worktree at a unique path. The worktree is preserved
        after creation — call cleanup() to remove it.

        Args:
            branch_prefix: Prefix for the task branch name. Defaults to "task".

        Returns:
            A Workspace with the worktree path, branch name, and target repo.

        Raises:
            WorktreeCreationError: If the worktree or branch cannot be created.
        """
        branch_name = f"{branch_prefix}/{uuid.uuid4().hex[:12]}"
        base_dir = self._get_base_dir()
        worktree_path = base_dir / branch_name.replace("/", "-")

        # Create the worktree with a new branch
        result = self._run_git([
            "worktree", "add", "-b", branch_name, str(worktree_path)
        ])
        if result.returncode != 0:
            raise WorktreeCreationError(
                f"Failed to create worktree: {result.stderr.strip() or result.stdout.strip()}"
            )

        return Workspace(
            path=str(worktree_path),
            branch=branch_name,
            target_repo=self._target_repo,
        )

    def has_uncommitted_changes(self, workspace: Workspace) -> bool:
        """Check if a workspace has uncommitted changes.

        Args:
            workspace: The workspace to check.

        Returns:
            True if there are uncommitted changes, False otherwise.
        """
        result = self._run_git(["status", "--porcelain"], cwd=workspace.path)
        if result.returncode != 0:
            return True  # Assume changes if we can't check — safer
        return bool(result.stdout.strip())

    def cleanup(self, workspace: Workspace, force: bool = False) -> None:
        """Safely remove a worktree and its branch.

        By default, refuses to remove a worktree that has uncommitted
        changes. Use force=True to override (after caller has verified
        changes are not needed).

        Args:
            workspace: The workspace to clean up.
            force: If True, remove even if uncommitted changes exist.

        Raises:
            UncommittedChangesError: If the workspace has uncommitted
                changes and force is False.
            CleanupError: If the worktree or branch cannot be removed.
        """
        # Check for uncommitted changes unless forced
        if not force and self.has_uncommitted_changes(workspace):
            raise UncommittedChangesError(
                f"Worktree at {workspace.path} has uncommitted changes. "
                f"Use force=True to override, or commit or stash changes first."
            )

        # Remove the worktree
        result = self._run_git([
            "worktree", "remove", workspace.path, "--force" if force else ""
        ])
        # Filter empty args
        if result.returncode != 0:
            # Try without the empty string arg (in case it was passed)
            result = self._run_git([
                "worktree", "remove", workspace.path
            ] + (["--force"] if force else []))
            if result.returncode != 0:
                raise CleanupError(
                    f"Failed to remove worktree: {result.stderr.strip() or result.stdout.strip()}"
                )

        # Delete the task branch (it was created by us, never the main branch)
        result = self._run_git([
            "branch", "-D", workspace.branch
        ])
        if result.returncode != 0:
            # Branch may already be deleted or merged — not critical
            pass

    def get_active_worktrees(self) -> list[str]:
        """List active worktree paths for this target repository.

        Returns:
            List of worktree paths (excluding the main worktree).
        """
        result = self._run_git(["worktree", "list", "--porcelain"])
        if result.returncode != 0:
            return []

        worktrees = []
        for line in result.stdout.strip().split("\n"):
            if line.startswith("worktree "):
                path = line[len("worktree "):]
                if path != self._target_repo:
                    worktrees.append(path)
        return worktrees


class InvalidTargetRepositoryError(Exception):
    """Raised when the target repository is invalid or is Vishwakarma's own."""


class WorktreeCreationError(Exception):
    """Raised when a worktree cannot be created."""


class CleanupError(Exception):
    """Raised when a worktree cannot be cleaned up."""


class UncommittedChangesError(CleanupError):
    """Raised when cleanup is attempted on a workspace with uncommitted changes."""