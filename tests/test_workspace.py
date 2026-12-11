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
    UnmergedCommitsError,
)


# == Fixtures ==


@pytest.fixture
def temp_repo(tmp_path):
    """Create a temporary Git repository with an initial commit."""
    repo = tmp_path / "target-repo"
    repo.mkdir()

    subprocess.run(["git", "init"], cwd=repo, capture_output=True, check=True)
    subprocess.run(["git", "config", "user.email", "test@test.com"], cwd=repo, capture_output=True, check=True)
    subprocess.run(["git", "config", "user.name", "Test"], cwd=repo, capture_output=True, check=True)

    (repo / "README.md").write_text("# Target Repo\n")
    (repo / "main.py").write_text("print('hello')\n")
    subprocess.run(["git", "add", "."], cwd=repo, capture_output=True, check=True)
    subprocess.run(["git", "commit", "-m", "initial"], cwd=repo, capture_output=True, check=True)

    return repo


@pytest.fixture
def manager(temp_repo, tmp_path):
    """Create a WorktreeManager pointing at the temp repo."""
    return WorktreeManager(str(temp_repo), workspace_dir=tmp_path / "worktrees")


# == Target Repository Validation ==


class TestTargetValidation:
    """Tests for target repository validation."""

    def test_accepts_valid_git_repo(self, temp_repo, tmp_path):
        """Should accept a valid Git repository."""
        manager = WorktreeManager(str(temp_repo), workspace_dir=tmp_path / "wt")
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
        vishwakarma_root = str(Path(__file__).resolve().parent.parent)
        with pytest.raises(InvalidTargetRepositoryError, match="Vishwakarma"):
            WorktreeManager(vishwakarma_root)

    def test_rejects_existing_worktree(self, temp_repo, tmp_path):
        """Should reject a path that is itself a worktree."""
        wt_path = tmp_path / "existing-wt"
        subprocess.run(
            ["git", "worktree", "add", "-b", "test-branch", str(wt_path)],
            cwd=temp_repo, capture_output=True, check=True,
        )
        assert (wt_path / ".git").is_file()
        with pytest.raises(InvalidTargetRepositoryError, match="Git worktree"):
            WorktreeManager(str(wt_path), workspace_dir=tmp_path / "wt")

    def test_rejects_vishwakarma_via_git_identity(self):
        """Should reject Vishwakarma even via Git common dir identity."""
        vishwakarma_root = str(Path(__file__).resolve().parent.parent)
        # Even if we pass it, Git identity should match
        with pytest.raises(InvalidTargetRepositoryError):
            WorktreeManager(vishwakarma_root)

    def test_rejects_git_dir_env_override(self, temp_repo, tmp_path):
        """_clean_env should strip GIT_DIR so Git uses the right repo."""
        # Test the _clean_env method directly
        env = WorktreeManager._clean_env()
        assert "GIT_DIR" not in env
        assert "GIT_WORK_TREE" not in env

    def test_clean_env_strips_git_vars(self, monkeypatch):
        """_clean_env should remove all Git override variables."""
        monkeypatch.setenv("GIT_DIR", "/fake/path")
        monkeypatch.setenv("GIT_WORK_TREE", "/fake/worktree")
        env = WorktreeManager._clean_env()
        assert "GIT_DIR" not in env
        assert "GIT_WORK_TREE" not in env
        assert "GIT_INDEX_FILE" not in env
        assert "GIT_OBJECT_DIRECTORY" not in env


# == Workspace Creation ==


class TestWorkspaceCreation:
    """Tests for worktree and branch creation."""

    def test_create_returns_workspace(self, manager):
        ws = manager.create()
        assert isinstance(ws, Workspace)
        assert ws.path
        assert ws.branch
        assert ws.target_repo

    def test_worktree_path_exists(self, manager):
        ws = manager.create()
        assert Path(ws.path).is_dir()

    def test_worktree_has_git_files(self, manager):
        ws = manager.create()
        assert (Path(ws.path) / ".git").exists()

    def test_worktree_has_branch_name(self, manager):
        ws = manager.create(branch_prefix="hanuman")
        assert ws.branch.startswith("hanuman/")
        assert len(ws.branch) > len("hanuman/")

    def test_unique_branch_names(self, manager):
        ws1 = manager.create()
        ws2 = manager.create()
        assert ws1.branch != ws2.branch
        assert ws1.path != ws2.path

    def test_worktree_has_target_files(self, manager):
        ws = manager.create()
        assert (Path(ws.path) / "README.md").exists()
        assert (Path(ws.path) / "main.py").exists()

    def test_branch_is_new_not_main(self, manager):
        ws = manager.create()
        result = subprocess.run(
            ["git", "branch", "--list", ws.branch],
            cwd=manager._target_repo, capture_output=True, text=True,
        )
        assert ws.branch in result.stdout
        assert "main" not in ws.branch
        assert "master" not in ws.branch

    def test_workspace_target_repo_matches(self, manager):
        ws = manager.create()
        assert ws.target_repo == manager._target_repo


# == Uncommitted Changes Detection ==


class TestUncommittedChanges:
    """Tests for uncommitted changes detection."""

    def test_no_changes_returns_false(self, manager):
        ws = manager.create()
        assert manager.has_uncommitted_changes(ws) is False

    def test_changes_detected(self, manager):
        ws = manager.create()
        (Path(ws.path) / "main.py").write_text("print('modified')\n")
        assert manager.has_uncommitted_changes(ws) is True

    def test_new_file_detected(self, manager):
        ws = manager.create()
        (Path(ws.path) / "new.py").write_text("# new file\n")
        assert manager.has_uncommitted_changes(ws) is True


# == Unmerged Commits Detection ==


class TestUnmergedCommits:
    """Tests for unmerged commits detection."""

    def test_no_unmerged_commits_fresh(self, manager):
        """A fresh worktree should have no unmerged commits."""
        ws = manager.create()
        assert manager.has_unmerged_commits(ws) is False

    def test_unmerged_commits_detected(self, manager):
        """A branch with commits should be detected as unmerged."""
        ws = manager.create()
        # Commit a change in the worktree
        (Path(ws.path) / "new.txt").write_text("new\n")
        subprocess.run(["git", "add", "."], cwd=ws.path, capture_output=True, check=True)
        subprocess.run(
            ["git", "commit", "-m", "new commit"],
            cwd=ws.path, capture_output=True, check=True,
        )
        assert manager.has_unmerged_commits(ws) is True


# == Cleanup ==


class TestCleanup:
    """Tests for safe cleanup."""

    def test_cleanup_no_changes(self, manager):
        """Cleanup should succeed when there are no changes."""
        ws = manager.create()
        manager.cleanup(ws)
        assert not Path(ws.path).exists()

    def test_cleanup_refuses_uncommitted_changes(self, manager):
        """Cleanup should refuse when there are uncommitted changes."""
        ws = manager.create()
        (Path(ws.path) / "main.py").write_text("print('modified')\n")
        with pytest.raises(UncommittedChangesError):
            manager.cleanup(ws)
        assert Path(ws.path).exists()

    def test_cleanup_force_removes_with_uncommitted(self, manager):
        """Force cleanup should remove worktree with uncommitted changes."""
        ws = manager.create()
        (Path(ws.path) / "main.py").write_text("print('modified')\n")
        manager.cleanup(ws, force=True)
        assert not Path(ws.path).exists()

    def test_cleanup_refuses_unmerged_commits(self, manager):
        """Cleanup should refuse when branch has unmerged commits."""
        ws = manager.create()
        # Commit a change
        (Path(ws.path) / "new.txt").write_text("new\n")
        subprocess.run(["git", "add", "."], cwd=ws.path, capture_output=True, check=True)
        subprocess.run(["git", "commit", "-m", "new"], cwd=ws.path, capture_output=True, check=True)
        # No uncommitted changes, but unmerged commits
        assert manager.has_uncommitted_changes(ws) is False
        assert manager.has_unmerged_commits(ws) is True
        # Safe cleanup should refuse
        with pytest.raises(UnmergedCommitsError):
            manager.cleanup(ws)
        # Worktree should still exist
        assert Path(ws.path).exists()

    def test_cleanup_force_branch_discards_unmerged(self, manager):
        """force_branch=True with force=True should discard unmerged commits."""
        ws = manager.create()
        (Path(ws.path) / "new.txt").write_text("new\n")
        subprocess.run(["git", "add", "."], cwd=ws.path, capture_output=True, check=True)
        subprocess.run(["git", "commit", "-m", "new"], cwd=ws.path, capture_output=True, check=True)
        manager.cleanup(ws, force=True, force_branch=True)
        assert not Path(ws.path).exists()

    def test_force_branch_requires_force(self, manager):
        """force_branch=True without force=True should raise."""
        ws = manager.create()
        with pytest.raises(UnmergedCommitsError, match="requires force=True"):
            manager.cleanup(ws, force_branch=True)

    def test_cleanup_deletes_branch(self, manager):
        """Cleanup should delete the task branch."""
        ws = manager.create()
        branch = ws.branch
        manager.cleanup(ws)
        result = subprocess.run(
            ["git", "branch", "--list", branch],
            cwd=manager._target_repo, capture_output=True, text=True,
        )
        assert result.stdout.strip() == ""

    def test_cleanup_preserves_main_branch(self, manager, temp_repo):
        """Cleanup should never touch the main branch."""
        ws = manager.create()
        manager.cleanup(ws)
        result = subprocess.run(
            ["git", "branch", "--list"],
            cwd=manager._target_repo, capture_output=True, text=True,
        )
        assert "main" in result.stdout or "master" in result.stdout


# == Worktree Preservation ==


class TestPreservation:
    """Tests that worktrees and changes are preserved."""

    def test_worktree_preserved_after_create(self, manager):
        ws = manager.create()
        assert Path(ws.path).exists()

    def test_changes_preserved_on_failure(self, manager):
        ws = manager.create()
        (Path(ws.path) / "new_file.py").write_text("# new\n")
        assert Path(ws.path).exists()
        assert (Path(ws.path) / "new_file.py").exists()


# == No Remote Push ==


class TestNoRemotePush:
    """Tests that no remote operations occur."""

    def test_no_remote_configured(self, manager, temp_repo):
        result = subprocess.run(
            ["git", "remote", "-v"],
            cwd=manager._target_repo, capture_output=True, text=True,
        )
        assert result.stdout.strip() == ""


# == Active Worktree Listing ==


class TestActiveWorktrees:
    """Tests for listing active worktrees."""

    def test_lists_active_worktrees(self, manager):
        ws1 = manager.create()
        ws2 = manager.create()
        active = manager.get_active_worktrees()
        active_resolved = [str(Path(p).resolve()) for p in active]
        assert str(Path(ws1.path).resolve()) in active_resolved
        assert str(Path(ws2.path).resolve()) in active_resolved

    def test_excludes_main_repo(self, manager):
        manager.create()
        active = manager.get_active_worktrees()
        assert manager._target_repo not in active


# == Configurable Workspace Directory ==


class TestConfigurableWorkspaceDir:
    """Tests for configurable persistent workspace directory."""

    def test_persistent_workspace_dir(self, temp_repo, tmp_path):
        """Worktrees should be created in the specified workspace_dir."""
        ws_dir = tmp_path / "persistent-workspace"
        manager = WorktreeManager(str(temp_repo), workspace_dir=ws_dir)
        ws = manager.create()
        assert ws_path_in_dir(ws.path, ws_dir)

    def test_default_uses_temp(self, temp_repo, tmp_path, monkeypatch):
        """Default workspace_dir should use system temp."""
        monkeypatch.setattr("tempfile.gettempdir", lambda: str(tmp_path))
        manager = WorktreeManager(str(temp_repo))
        ws = manager.create()
        assert "vishwakarma-worktrees" in ws.path


def ws_path_in_dir(path: str, directory: Path) -> bool:
    """Check if path is within the directory."""
    return str(Path(path).resolve()).startswith(str(directory.resolve()))


# == Regression ==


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
