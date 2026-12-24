"""Git worktree workspace management for Vishwakarma.

Provides isolated workspaces for coding agents (like Hanuman) using
Git worktrees. Worktrees are separate working directories linked to
the same repository, allowing agents to operate on code without
touching Vishwakarma's own source.

IMPORTANT: Git worktrees provide workspace separation, NOT security
isolation. Worktrees share the same OS process and user permissions.
They do not sandbox filesystem access, network access, or environment
variables. Do not rely on worktree isolation for security boundaries.

A WorktreeManager:
1. Accepts an explicitly specified target Git repository path.
2. Rejects Vishwakarma's own repository (by Git identity, not just path)
   and invalid repositories.
3. Creates a dedicated worktree and a unique task branch.
4. Provides the worktree path and branch name.
5. Preserves worktrees and partial changes on success or failure.
6. Supports explicit, safe cleanup that does not silently delete
   uncommitted changes or unmerged commits.
7. Never modifies the target repository's main branch or pushes
   changes remotely.

Cleanup distinguishes between:
- Uncommitted (dirty working tree) changes -- checked before removal.
- Committed but unmerged branches -- git branch -d refuses by default;
  git branch -D (force-delete branch) requires explicit force_branch=True.

This is an infrastructure component, not an agent. It has no LLM,
no agent execution lifecycle, and no autonomous decision-making.
"""

from dataclasses import dataclass
from pathlib import Path
import os
import subprocess
import uuid


# Path to Vishwakarma's own repository root (for self-rejection)
# workspace.py is at src/vishwakarma/workspace.py -- 3 parents up = repo root
_VISHWAKARMA_ROOT = Path(__file__).resolve().parent.parent.parent

# Environment variables that can override Git repository selection.
# These are stripped from subprocess environments to prevent accidental
# operations on the wrong repository.
_GIT_OVERRIDE_ENV = (
    "GIT_DIR",
    "GIT_WORK_TREE",
    "GIT_INDEX_FILE",
    "GIT_OBJECT_DIRECTORY",
    "GIT_ALTERNATE_OBJECT_DIRECTORIES",
    "GIT_NAMESPACE",
    "GIT_QUARANTINE_PATH",
)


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
    a unique task branch. Worktrees are preserved after creation --
    cleanup is explicit and safe (refuses to delete if uncommitted
    changes or unmerged commits exist).

    The manager never:
    - Modifies the target repository's main branch.
    - Pushes changes to any remote.
    - Silently deletes uncommitted changes or unmerged commits.
    - Creates worktrees in Vishwakarma's own repository.

    Args:
        target_repo: Path to the target Git repository.
        workspace_dir: Optional persistent directory for worktrees.
            If None, uses a subdirectory under the system temp directory.
            If set, worktrees are created there and persist across restarts.

    Raises:
        InvalidTargetRepositoryError: If the target is not a valid Git repo,
            is Vishwakarma's own repo, or is already a worktree.

    Note:
        Git worktrees provide workspace separation, not security isolation.
        They share the same OS process and user permissions. Do not rely on
        worktree isolation for security boundaries.
    """

    def __init__(
        self,
        target_repo: str | Path,
        workspace_dir: str | Path | None = None,
    ):
        target = Path(target_repo).resolve()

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

        # Reject if it is already a worktree (worktrees have a .git file, not dir)
        if git_dir.is_file():
            raise InvalidTargetRepositoryError(
                f"Target appears to be a Git worktree, not a main repository: {target}"
            )

        # Reject Vishwakarma's own repository using Git identity
        self._reject_if_vishwakarma(target)

        self._target_repo = str(target)
        self._issued_worktrees: dict[str, Workspace] = {}
        self._sandbox_owners: dict[str, str] = {}
        self._workspace_dir = Path(workspace_dir).absolute() if workspace_dir else None

    def _reject_if_vishwakarma(self, target: Path) -> None:
        """Reject if the target is Vishwakarma's own repository.

        Uses Git repository identity (common dir) for robust detection
        rather than simple path comparison. This catches linked
        worktrees, symbolic links, and path aliases that resolve to
        the same repository.
        """
        target_common = self._git_common_dir(target)
        vishwakarma_common = self._git_common_dir(_VISHWAKARMA_ROOT)

        if target_common is not None and vishwakarma_common is not None:
            if Path(target_common).resolve() == Path(vishwakarma_common).resolve():
                raise InvalidTargetRepositoryError(
                    "Target repository cannot be Vishwakarma's own repository "
                    "(Git identity match)"
                )

        # Also check direct path comparison as fallback
        if target.resolve() == _VISHWAKARMA_ROOT.resolve():
            raise InvalidTargetRepositoryError(
                "Target repository cannot be Vishwakarma's own repository"
            )

    @staticmethod
    def _git_common_dir(repo_path: Path) -> str | None:
        """Get the Git common directory for a repository.

        Returns the resolved path from git rev-parse --git-common-dir,
        or None if the path is not a valid Git repository.
        """
        try:
            result = subprocess.run(
                ["git", "rev-parse", "--git-common-dir"],
                capture_output=True,
                text=True,
                cwd=str(repo_path),
                timeout=10,
                env=WorktreeManager._clean_env(),
            )
            if result.returncode == 0:
                common = result.stdout.strip()
                if common:
                    # Resolve relative to the repo path (git may return a relative path)
                    return str((repo_path / common).resolve())
        except (subprocess.TimeoutExpired, FileNotFoundError):
            pass
        return None

    @staticmethod
    def _clean_env() -> dict[str, str]:
        """Return a copy of the environment with Git override vars removed.

        Strips GIT_DIR, GIT_WORK_TREE, and related variables that could
        cause Git to operate on the wrong repository.
        """
        env = dict(os.environ)
        for var in _GIT_OVERRIDE_ENV:
            env.pop(var, None)
        return env

    def _get_workspace_dir(self) -> Path:
        """Resolve the base directory for worktree creation."""
        if self._workspace_dir:
            base = self._workspace_dir
        else:
            import tempfile
            base = Path(tempfile.gettempdir()) / "vishwakarma-worktrees"
        base.mkdir(parents=True, exist_ok=True)
        return base

    def _run_git(self, args: list[str], cwd: str | None = None) -> subprocess.CompletedProcess:
        """Run a git command with a clean environment.

        Git override environment variables are stripped to prevent
        accidental operations on the wrong repository.
        """
        return subprocess.run(
            ["git"] + args,
            capture_output=True,
            text=True,
            cwd=cwd or self._target_repo,
            timeout=30,
            env=self._clean_env(),
        )

    def create(self, branch_prefix: str = "task") -> Workspace:
        """Create an isolated worktree with a unique task branch.

        Creates a new branch from the target repository's current HEAD
        and a worktree at a unique path. The worktree is preserved
        after creation -- call cleanup() to remove it.

        Args:
            branch_prefix: Prefix for the task branch name. Defaults to "task".

        Returns:
            A Workspace with the worktree path, branch name, and target repo.

        Raises:
            WorktreeCreationError: If the worktree or branch cannot be created.
        """
        branch_name = f"{branch_prefix}/{uuid.uuid4().hex[:12]}"
        base_dir = self._get_workspace_dir()
        worktree_path = base_dir / branch_name.replace("/", "-")

        result = self._run_git([
            "-c", f"core.hooksPath={os.devnull}", "worktree", "add", "-b", branch_name, str(worktree_path)
        ])
        if result.returncode != 0:
            raise WorktreeCreationError(
                f"Failed to create worktree: {result.stderr.strip() or result.stdout.strip()}"
            )

        workspace = Workspace(
            path=str(worktree_path),
            branch=branch_name,
            target_repo=self._target_repo,
        )
        self._issued_worktrees[workspace.path] = workspace
        return workspace

    def verify_workspace(self, root: str) -> Workspace:
        """Only accept this manager's worktrees still attached to the expected repository."""
        workspace = self._issued_worktrees.get(root)
        if workspace is None or Path(root).resolve() != Path(root):
            raise InvalidTargetRepositoryError("Unknown task worktree")
        result = self._run_git(
            ["rev-parse", "--path-format=absolute", "--git-common-dir", "--show-toplevel",
             "--symbolic-full-name", "HEAD"], cwd=root,
        )
        lines = result.stdout.splitlines()
        if (result.returncode or len(lines) != 3
                or Path(lines[0]).resolve() != Path(self._target_repo, ".git").resolve()
                or Path(lines[1]).resolve() != Path(root)
                or lines[2] != "refs/heads/" + workspace.branch):
            raise InvalidTargetRepositoryError("Worktree identity changed")
        return workspace

    def bind_sandbox(self, root: str, task_id: str) -> None:
        """Reserve a worktree for a single task for its managed lifetime."""
        if self._sandbox_owners.setdefault(root, task_id) != task_id:
            raise InvalidTargetRepositoryError("Worktree already bound to another task")

    def verify_sources(self, root: str, names: tuple[str, ...]) -> None:
        """Limit snapshots to explicitly selected Git-tracked paths."""
        result = self._run_git(["--literal-pathspecs", "ls-files", "-z", "--", *names], cwd=root)
        if result.returncode or set(result.stdout.split("\0")[:-1]) != set(names):
            raise InvalidTargetRepositoryError("Source is not tracked by the task repository")

    def has_uncommitted_changes(self, workspace: Workspace) -> bool:
        """Check if a workspace has uncommitted (dirty working tree) changes.

        Args:
            workspace: The workspace to check.

        Returns:
            True if there are uncommitted changes, False otherwise.
        """
        result = self._run_git(["status", "--porcelain"], cwd=workspace.path)
        if result.returncode != 0:
            return True
        return bool(result.stdout.strip())

    def has_unmerged_commits(self, workspace: Workspace) -> bool:
        """Check if the workspace branch has commits not in the target HEAD.

        This checks whether the branch contains commits that would be
        lost if the branch were deleted. It does NOT check for uncommitted
        (dirty working tree) changes -- use has_uncommitted_changes() for that.

        Args:
            workspace: The workspace to check.

        Returns:
            True if the branch has unmerged commits, False otherwise.
        """
        result = self._run_git([
            "rev-list", "--count", f"HEAD..{workspace.branch}"
        ])
        if result.returncode != 0:
            return True
        try:
            count = int(result.stdout.strip())
            return count > 0
        except ValueError:
            return True

    def cleanup(
        self,
        workspace: Workspace,
        force: bool = False,
        force_branch: bool = False,
    ) -> None:
        """Safely remove a worktree and its branch.

        By default, refuses to remove a worktree that has uncommitted
        changes. Use force=True to override worktree removal.

        By default, uses git branch -d (safe delete) which refuses to
        delete branches with unmerged commits. Use force_branch=True
        to use git branch -D (force delete) which discards unmerged
        commits. force_branch=True requires force=True as a safety gate.

        Args:
            workspace: The workspace to clean up.
            force: If True, remove the worktree even if it has
                uncommitted (dirty) changes.
            force_branch: If True, force-delete the branch even if it
                has unmerged commits. Requires force=True.

        Raises:
            UncommittedChangesError: If the workspace has uncommitted
                changes and force is False.
            UnmergedCommitsError: If the branch has unmerged commits and
                force_branch is False (or force is False).
            CleanupError: If the worktree or branch cannot be removed.
        """
        # force_branch requires force
        if force_branch and not force:
            raise UnmergedCommitsError(
                f"force_branch=True requires force=True for safety. "
                f"Branch '{workspace.branch}' may have unmerged commits."
            )

        # Check for uncommitted changes unless forced
        if not force and self.has_uncommitted_changes(workspace):
            raise UncommittedChangesError(
                f"Worktree at {workspace.path} has uncommitted changes. "
                f"Use force=True to override, or commit or stash changes first."
            )

        # Check for unmerged commits unless force_branch is set
        if not force_branch and self.has_unmerged_commits(workspace):
            raise UnmergedCommitsError(
                f"Branch '{workspace.branch}' has unmerged commits. "
                f"Use force_branch=True (with force=True) to discard them, "
                f"or merge the branch first."
            )

        # Remove the worktree
        result = self._run_git([
            "worktree", "remove", workspace.path
        ] + (["--force"] if force else []))
        if result.returncode != 0:
            raise CleanupError(
                f"Failed to remove worktree: {result.stderr.strip() or result.stdout.strip()}"
            )
        self._issued_worktrees.pop(workspace.path, None)
        self._sandbox_owners.pop(workspace.path, None)

        # Delete the task branch -- safe by default, force only if requested
        branch_delete_flag = "-D" if (force_branch and force) else "-d"
        result = self._run_git([
            "branch", branch_delete_flag, workspace.branch
        ])
        if result.returncode != 0:
            if not force_branch:
                raise CleanupError(
                    f"Failed to delete branch '{workspace.branch}': "
                    f"{result.stderr.strip() or result.stdout.strip()}"
                )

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
    """Raised when a worktree or branch cannot be cleaned up."""


class UncommittedChangesError(CleanupError):
    """Raised when cleanup is attempted on a workspace with uncommitted (dirty) changes."""


class UnmergedCommitsError(CleanupError):
    """Raised when branch deletion is attempted on a branch with unmerged commits."""
