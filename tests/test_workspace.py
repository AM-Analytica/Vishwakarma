"""Tests for Git worktree workspace management.

Uses temporary local Git repositories created in the system temp
directory. No network, no remote, no Codex, no LLM calls.
"""

import os
import subprocess
from pathlib import Path

import pytest

from vishwakarma.workspace import (
    WorktreeManager,
    Workspace,
    InvalidTargetRepositoryError,
    WorktreeCreationError,
    CleanupError,
    UncommittedChangesError,
)


# ── Fixtures ──────────────────────────────────────────────────────


@pytest.fixture
def temp_repo(tmp_path):
    """Create a temporary Git repository with an initial commit."""
    repo = tmp_path / "target-repo"
    repo.mkdir()

    # Initialize git repo
    subprocess.run(["git", "init"], cwd=repo, capture_output=True, check=True)
    subprocess.run(["git", "config", "user.email", "test@test.com"], cwd=repo, capture_output=True, check=True)
    subprocess.run(["git", "config", "user.name", "Test"], cwd=repo, capture_output=True, check=True)

    # Create initial content and commit
    (repo / "README.md").write_text("# Target Repo\n")
    (repo / "main.py").write_text("print('hello')\n")
    subprocess.run(["git", "add", "."], cwd=repo, capture_output=True, check=True)
    subprocess.run(["git", "commit", "-m", "initial"], cwd=repo, capture_output=True, check=True)

    return repo


@pytest.fixture
def manager(temp_repo, tmp_path):
    """Create a WorktreeManager pointing at the temp repo."""
    return WorktreeManager(str(temp_repo), base_dir=tmp_path / "worktrees")


# ── Target Repository Validation ─────────────────────────────────


class TestTargetValidation:
    """Tests for target repository validation."""

    def test_accepts_valid_git_repo(self, temp_repo, tmp_path):
        """Should accept a valid Git repository."""
        manager = WorktreeManager(str(temp_repo), base_dir=tmp_path / "wt")
        assert manager._target_repo == str(temp_repo.resolve())

    def test_rejects_nonexistent_path(self, tmp_path):
        """Should reject a nonexistent path."""
        with pytest.raises(InvalidTargetRepositoryError, match="not a directory"):
            WorktreeManager(str(tmp_path / "nonexistent"))

    def test_rejects_non_git_directory(self, tmp_path):
        """Should reject a directory without .git."""
        d = tmp_path / "not-a-repo"
        d.mkdir()
        with pytest.raises(InvalidTargetRepositoryError, match="not a Git repository"):
            WorktreeManager(str(d))

    def test_rejects_vishwakarma_own_repo(self):
        """Should reject Vishwakarma's own repository."""
        # Use the actual Vishwakarma repo path (parent of tests/)
        vishwakarma_root = str(Path(__file__).resolve().parent.parent)
        with pytest.raises(InvalidTargetRepositoryError, match="Vishwakarma"):
            WorktreeManager(vishwakarma_root)

    def test_rejects_existing_worktree(self, temp_repo, tmp_path):
        """Should reject a path that is itself a worktree."""
        # Create a worktree from the temp repo
        wt_path = tmp_path / "existing-wt"
        subprocess.run(
            ["git", "worktree", "add", "-b", "test-branch", str(wt_path)],
            cwd=temp_repo, capture_output=True, check=True,
        )
        # wt_path is now a worktree — .git is a file, not a dir
        assert (wt_path / ".git").is_file()
        with pytest.raises(InvalidTargetRepositoryError, match="Git worktree"):
            WorktreeManager(str(wt_path), base_dir=tmp_path / "wt")


# ── Workspace Creation ────────────────────────────────────────────


class TestWorkspaceCreation:
    """Tests for worktree and branch creation."""

    def test_create_returns_workspace(self, manager):
        """create() should return a Workspace."""
        ws = manager.create()
        assert isinstance(ws, Workspace)
        assert ws.path
        assert ws.branch
        assert ws.target_repo

    def test_worktree_path_exists(self, manager):
        """The worktree directory should exist after creation."""
        ws = manager.create()
        assert Path(ws.path).is_dir()

    def test_worktree_has_git_files(self, manager):
        """The worktree should have a .git file (worktree pointer)."""
        ws = manager.create()
        assert (Path(ws.path) / ".git").exists()

    def test_worktree_has_branch_name(self, manager):
        """The workspace should have a branch name with prefix."""
        ws = manager.create(branch_prefix="hanuman")
        assert ws.branch.startswith("hanuman/")
        assert len(ws.branch) > len("hanuman/")

    def test_unique_branch_names(self, manager):
        """Each create() call should produce a unique branch name."""
        ws1 = manager.create()
        ws2 = manager.create()
        assert ws1.branch != ws2.branch
        assert ws1.path != ws2.path

    def test_worktree_has_target_files(self, manager):
        """The worktree should contain the target repo's files."""
        ws = manager.create()
        assert (Path(ws.path) / "README.md").exists()
        assert (Path(ws.path) / "main.py").exists()

    def test_branch_is_new_not_main(self, manager):
        """The created branch should not be the main branch."""
        ws = manager.create()
        # The branch should be a new branch, not main/master
        result = subprocess.run(
            ["git", "branch", "--list", ws.branch],
            cwd=manager._target_repo, capture_output=True, text=True,
        )
        assert ws.branch in result.stdout
        assert "main" not in ws.branch
        assert "master" not in ws.branch

    def test_workspace_target_repo_matches(self, manager):
        """Workspace.target_repo should match the manager's target."""
        ws = manager.create()
        assert ws.target_repo == manager._target_repo


# ── Uncommitted Changes Detection ─────────────────────────────────


class TestUncommittedChanges:
    """Tests for uncommitted changes detection."""

    def test_no_changes_returns_false(self, manager):
        """A fresh worktree should have no uncommitted changes."""
        ws = manager.create()
        assert manager.has_uncommitted_changes(ws) is False

    def test_changes_detected(self, manager):
        """Uncommitted file changes should be detected."""
        ws = manager.create()
        # Modify a file
        (Path(ws.path) / "main.py").write_text("print('modified')\n")
        assert manager.has_uncommitted_changes(ws) is True

    def test_new_file_detected(self, manager):
        """A new untracked file should be detected."""
        ws = manager.create()
        (Path(ws.path) / "new.py").write_text("# new file\n")
        assert manager.has_uncommitted_changes(ws) is True


# ── Cleanup ───────────────────────────────────────────────────────


class TestCleanup:
    """Tests for safe cleanup."""

    def test_cleanup_no_changes(self, manager):
        """Cleanup should succeed when there are no uncommitted changes."""
        ws = manager.create()
        manager.cleanup(ws)
        assert not Path(ws.path).exists()

    def test_cleanup_refuses_uncommitted_changes(self, manager):
        """Cleanup should refuse when there are uncommitted changes."""
        ws = manager.create()
        (Path(ws.path) / "main.py").write_text("print('modified')\n")
        with pytest.raises(UncommittedChangesError):
            manager.cleanup(ws)
        # Worktree should still exist
        assert Path(ws.path).exists()

    def test_cleanup_force_removes_with_changes(self, manager):
        """Force cleanup should remove worktree even with changes."""
        ws = manager.create()
        (Path(ws.path) / "main.py").write_text("print('modified')\n")
        manager.cleanup(ws, force=True)
        assert not Path(ws.path).exists()

    def test_cleanup_deletes_branch(self, manager):
        """Cleanup should delete the task branch."""
        ws = manager.create()
        branch = ws.branch
        manager.cleanup(ws)
        # Branch should be deleted from target repo
        result = subprocess.run(
            ["git", "branch", "--list", branch],
            cwd=manager._target_repo, capture_output=True, text=True,
        )
        assert result.stdout.strip() == ""

    def test_cleanup_preserves_main_branch(self, manager, temp_repo):
        """Cleanup should never touch the main branch."""
        ws = manager.create()
        manager.cleanup(ws)
        # Main branch should still exist
        result = subprocess.run(
            ["git", "branch", "--list"],
            cwd=manager._target_repo, capture_output=True, text=True,
        )
        assert "main" in result.stdout or "master" in result.stdout


# ── Worktree Preservation ─────────────────────────────────────────


class TestPreservation:
    """Tests that worktrees and changes are preserved."""

    def test_worktree_preserved_after_create(self, manager):
        """Worktree should persist after create (not auto-cleaned)."""
        ws = manager.create()
        assert Path(ws.path).exists()

    def test_changes_preserved_on_failure(self, manager):
        """Uncommitted changes should be preserved if cleanup is not called."""
        ws = manager.create()
        (Path(ws.path) / "new_file.py").write_text("# new\n")
        # Don't call cleanup — the worktree should still exist with changes
        assert Path(ws.path).exists()
        assert (Path(ws.path) / "new_file.py").exists()


# ── No Remote Push ─────────────────────────────────────────────────


class TestNoRemotePush:
    """Tests that no remote operations occur."""

    def test_no_remote_configured(self, manager, temp_repo):
        """The temp repo should have no remotes (ensuring no push)."""
        result = subprocess.run(
            ["git", "remote", "-v"],
            cwd=manager._target_repo, capture_output=True, text=True,
        )
        assert result.stdout.strip() == ""


# ── Active Worktree Listing ────────────────────────────────────────


class TestActiveWorktrees:
    """Tests for listing active worktrees."""

    def test_lists_active_worktrees(self, manager):
        """get_active_worktrees should list created worktrees."""
        ws1 = manager.create()
        ws2 = manager.create()
        active = manager.get_active_worktrees()
        # Compare resolved paths (may differ in separator style)
        active_resolved = [str(Path(p).resolve()) for p in active]
        assert str(Path(ws1.path).resolve()) in active_resolved
        assert str(Path(ws2.path).resolve()) in active_resolved

    def test_excludes_main_repo(self, manager):
        """get_active_worktrees should not include the main repo path."""
        manager.create()
        active = manager.get_active_worktrees()
        assert manager._target_repo not in active


# ── Regression ────────────────────────────────────────────────────


class TestRegression:
    """Ensure existing Vishwakarma components still work."""

    def test_mock_maya_still_works(self):
        from vishwakarma.agents.maya import MayaAgent
        from vishwakarma.agents.base import AgentResult
        agent = MayaAgent()
        result = agent.run("test", {})
        assert isinstance(result, AgentResult)
        assert result.success is True

    def test_mock_hanuman_still_works(self):
        from vishwakarma.agents.hanuman import HanumanAgent
        from vishwakarma.agents.base import AgentResult
        agent = HanumanAgent()
        result = agent.run("test plan", {})
        assert isinstance(result, AgentResult)
        assert result.success is True

    def test_brahma_mock_workflow_still_works(self):
        from vishwakarma.graph import Brahma
        from vishwakarma.agents.maya import MayaAgent
        from vishwakarma.agents.hanuman import HanumanAgent
        brahma = Brahma(design_agent=MayaAgent(), coding_agent=HanumanAgent())
        result = brahma.run("test requirement")
        assert result["status"] == "completed"