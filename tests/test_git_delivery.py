from pathlib import Path
import subprocess

from vishwakarma.delivery import GhPullRequestClient, GitDeliveryService, GitleaksSecretScanner
from vishwakarma.dharma.interfaces import AuthorizationDecision, PolicyContext
from vishwakarma.workspace import Workspace


class AllowGateway:
    def __init__(self, deny=None):
        self.actions = []
        self.deny = deny

    def authorize(self, request, context):
        self.actions.append(request.action)
        if request.action == self.deny:
            return AuthorizationDecision.deny("test_denied")
        return AuthorizationDecision.allow("test", "test")


class FakePR:
    def __init__(self):
        self.calls = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        return "https://github.test/pr/1"


def git(repo, *args):
    return subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True, text=True)


def make_repo(tmp_path):
    repo = tmp_path / "repo"
    remote = tmp_path / "remote.git"
    subprocess.run(["git", "init", "--bare", str(remote)], check=True, capture_output=True)
    repo.mkdir()
    git(repo, "init")
    git(repo, "config", "user.name", "Fixture")
    git(repo, "config", "user.email", "fixture@example.org")
    (repo / "README.md").write_text("# target\n")
    git(repo, "add", "README.md")
    git(repo, "commit", "-m", "initial")
    git(repo, "checkout", "-b", "task/demo")
    git(repo, "remote", "add", "origin", str(remote))
    return repo


def test_delivery_commits_pushes_and_creates_mock_pr(tmp_path):
    repo = make_repo(tmp_path)
    (repo / "calculator.py").write_text("print('ok')\n")
    gateway = AllowGateway()
    pr = FakePR()
    scanned = []
    service = GitDeliveryService(
        gateway=gateway, context=PolicyContext(repository_id=str(repo), task_id="t"),
        pr_client=pr, secret_scanner=lambda root, paths: scanned.append(paths),
    )
    result = service.deliver(
        Workspace(str(repo), "task/demo", str(repo)),
        artifacts=("calculator.py",), title="feat: add calculator", test_results="passed",
    )
    assert result.success is True
    assert len(result.commit_sha) == 40
    assert result.pr_url.endswith("/1")
    assert scanned == [("calculator.py",)]
    assert gateway.actions == ["git.commit", "git.push", "pr.create"]
    assert git(repo, "status", "--porcelain").stdout == ""


def test_denied_push_preserves_worktree_and_does_not_create_pr(tmp_path):
    repo = make_repo(tmp_path)
    (repo / "calculator.py").write_text("print('ok')\n")
    pr = FakePR()
    service = GitDeliveryService(
        gateway=AllowGateway(deny="git.push"),
        context=PolicyContext(repository_id=str(repo), task_id="t"), pr_client=pr,
    )
    result = service.deliver(
        Workspace(str(repo), "task/demo", str(repo)), artifacts=("calculator.py",),
        title="feat: add calculator",
    )
    assert result.success is False
    assert result.preserved_workspace == str(repo)
    assert pr.calls == []
    assert (repo / "calculator.py").exists()


def test_unapproved_path_is_rejected_before_git(tmp_path):
    repo = make_repo(tmp_path)
    gateway = AllowGateway()
    service = GitDeliveryService(gateway=gateway, context=PolicyContext(repository_id=str(repo)))
    result = service.deliver(
        Workspace(str(repo), "task/demo", str(repo)), artifacts=("../secret",), title="bad",
    )
    assert result.success is False
    assert gateway.actions == []


def test_gh_adapter_returns_plain_url_and_targets_repository():
    def runner(args, **kwargs):
        return subprocess.CompletedProcess(args, 0, 'https://github.com/owner/repo/pull/2\n', "")
    assert GhPullRequestClient(runner, repository="owner/repo").create(title="t", body="b", head="h", base="main") == "https://github.com/owner/repo/pull/2"


def test_secret_scanner_fails_closed_when_unavailable(tmp_path):
    def runner(args, **kwargs):
        raise FileNotFoundError("gitleaks")
    scanner = GitleaksSecretScanner(runner=runner)
    try:
        scanner(tmp_path, ("README.md",))
    except RuntimeError as exc:
        assert "unavailable" in str(exc)
    else:
        raise AssertionError("missing scanner must stop delivery")
