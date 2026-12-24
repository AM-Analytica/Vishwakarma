"""M4.3.3 authorization, transfer and POC-17 evidence."""
import io
import os
import subprocess
import tarfile
from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock

import pytest

from vishwakarma.dharma.approval import ApprovalManager
from vishwakarma.dharma.audit import AuditLogger, AuditVerifier
from vishwakarma.dharma.capability import CapabilityIssuer
from vishwakarma.dharma.evaluator import DharmaEvaluator
from vishwakarma.dharma.gateway import DharmaGateway
from vishwakarma.dharma.governed_sandbox import GovernedSandbox
from vishwakarma.dharma.identity import AgentIdentity, IdentityRegistry, RepositoryIdentity
from vishwakarma.dharma.loader import PolicyLoader
from vishwakarma.sandbox import transfer
from vishwakarma.sandbox.docker_backend import DockerSandboxBackend
from vishwakarma.sandbox.models import SandboxConfig
from vishwakarma.workspace import InvalidTargetRepositoryError, WorktreeManager


@pytest.fixture
def session(tmp_path, request):
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "input.txt").write_bytes(b"hello")
    for args in (["init"], ["add", "input.txt"], ["-c", "user.name=Test",
                 "-c", "user.email=test@example.org", "commit", "-m", "fixture"]):
        subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True)
    manager = WorktreeManager(repo, tmp_path / "trees")
    workspace = manager.create()
    identities = IdentityRegistry()
    agent = AgentIdentity("hanuman", autonomy_level=1)
    identities.register_agent(agent)
    identities.register_repository(RepositoryIdentity(str(repo)))
    task = identities.create_task(agent.agent_id, str(repo), workspace.path)
    issuer = CapabilityIssuer()
    actions = frozenset("sandbox." + op for op in ("create", "inspect", "execute", "cancel", "apply"))
    cap = issuer.issue(agent, task, actions | {"code.execute", "file.write"},
                       frozenset(), frozenset({"worktree"}))
    approvals = ApprovalManager()
    audit = AuditLogger(str(tmp_path / "audit.log"))
    policy = PolicyLoader().load(Path("config/dharma-policy.yaml"))
    gateway = DharmaGateway(DharmaEvaluator(policy), audit,
                            approval_validator=approvals.validate_evidence,
                            approval_consumer=approvals.consume)
    backend = DockerSandboxBackend() if request.node.get_closest_marker("docker") else Mock()
    if isinstance(backend, Mock):
        backend.create_sandbox.return_value.task_id = task.task_id
        backend.create_sandbox.return_value.sandbox_id = "test-session"
        backend.transfer_archive.side_effect = [b"", transfer.snapshot(
            Path(workspace.path), ("input.txt",), 1000)]
    control = GovernedSandbox(
        gateway=gateway, backend=backend, identities=identities, issuer=issuer,
        capability=cap, manager=manager, config=SandboxConfig("conservative", "alpine:3.21", task.task_id),
    )
    try:
        yield control, backend, Path(workspace.path), approvals
    finally:
        control.close()
        audit.release()
        assert AuditVerifier.verify_file(str(tmp_path / "audit.log"))[0]


def approve(control, approvals, request):
    pending = approvals.request_approval(request.agent_id, request.task_id,
                                         control._task.repository_id, request.action,
                                         request.resource, request.canonical_digest())
    return approvals.approve(pending.request_id, "owner")


def archive(name="out.txt", kind=tarfile.REGTYPE):
    data = io.BytesIO()
    with tarfile.open(fileobj=data, mode="w") as tar:
        entry = tarfile.TarInfo(name)
        entry.type = kind
        entry.size = 3
        tar.addfile(entry, io.BytesIO(b"ok!"))
    return data.getvalue()


@pytest.mark.parametrize("name", [
    "../outside", "/etc/file", "x/../a", r"C:\file", r"\\server\share", "file:stream",
    "CON.txt", "aux", "dir./file", "a ", ".git/config", "a//b", "x~1", ".env.local",
])
def test_poc17_portable_paths(name):
    with pytest.raises(ValueError):
        transfer.validate_names((name,))


@pytest.mark.parametrize("names", [("a", "A"), ("Dir/x", "dir/y"), ("a/b", "a"), ("a", "a")])
def test_poc17_collisions(names):
    with pytest.raises(ValueError):
        transfer.validate_names(names)


@pytest.mark.parametrize("data", [
    archive("../outside"), archive("/outside"), archive(kind=tarfile.SYMTYPE),
    archive(kind=tarfile.LNKTYPE), archive(kind=tarfile.CHRTYPE),
    archive()[:512], archive()[:1024], archive() + archive(), archive()[:-1],
])
def test_poc17_rejected_batch(session, data):
    control, backend, root, _ = session
    control.start(("input.txt",))
    backend.transfer_archive.side_effect = None
    backend.transfer_archive.return_value = data
    before = set(root.iterdir())
    with pytest.raises(ValueError):
        control.prepare_artifacts(("out.txt",), "results")
    with pytest.raises(PermissionError):
        control.apply(None)
    assert set(root.iterdir()) == before
    assert not (root.parent / "outside").exists()


def test_source_secret_blocks_creation(session):
    control, backend, root, _ = session
    (root / "input.txt").write_bytes(b"api_key=" + b"synthetic" * 3)
    with pytest.raises(ValueError):
        control.start(("input.txt",))
    backend.create_sandbox.assert_not_called()


def test_revoked_task_denies_execution(session):
    control, backend, _, _ = session
    control.start(("input.txt",))
    control._identities.revoke_task(control._task.task_id)
    with pytest.raises(PermissionError):
        control.execute(("cat", "input.txt"))
    backend.execute.assert_not_called()


def test_wrong_repository_denied(session):
    control, backend, _, _ = session
    control._cap = replace(control._cap, repository_id="different")
    with pytest.raises(PermissionError):
        control.start(("input.txt",))
    backend.create_sandbox.assert_not_called()


def test_approval_bound_to_bytes_and_destination(session):
    control, backend, root, approvals = session
    control.start(("input.txt",))
    backend.transfer_archive.side_effect = None
    backend.transfer_archive.return_value = archive()
    request = control.prepare_artifacts(("out.txt",), "results")
    approval = approve(control, approvals, request)
    control.prepare_artifacts(("out.txt",), "other")
    with pytest.raises(PermissionError):
        control.apply(approval)
    assert not (root / "other").exists()
    control.prepare_artifacts(("out.txt",), "results")
    control.apply(approval)
    assert (root / "results/out.txt").read_bytes() == b"ok!"
    assert not approvals.validate_evidence(approval)
    control.prepare_artifacts(("out.txt",), "results")
    with pytest.raises(PermissionError):
        control.apply(approval)


def test_failed_staging_is_atomic(tmp_path, monkeypatch):
    root = tmp_path / "tree"
    root.mkdir()
    original = Path.open

    def fail_second(path, *args, **kwargs):
        if path.name == "second":
            raise OSError("disk full")
        return original(path, *args, **kwargs)

    monkeypatch.setattr(Path, "open", fail_second)
    with pytest.raises(OSError):
        transfer.publish(root, "results", {"first": b"a", "second": b"b"})
    assert list(tmp_path.iterdir()) == [root]
    assert not list(root.iterdir())


def test_poc17_reparse_point(tmp_path, monkeypatch):
    from types import SimpleNamespace
    import stat

    monkeypatch.setattr(Path, "lstat", lambda self: SimpleNamespace(
        st_mode=stat.S_IFDIR, st_file_attributes=stat.FILE_ATTRIBUTE_REPARSE_POINT))
    with pytest.raises(ValueError, match="reparse"):
        transfer.check_path(tmp_path)


def test_poc17_limits(monkeypatch):
    monkeypatch.setattr(transfer, "MAX_FILE", 2)
    with pytest.raises(ValueError):
        transfer.unpack(archive(), ("out.txt",))
    monkeypatch.setattr(transfer, "MAX_FILE", 3)
    monkeypatch.setattr(transfer, "MAX_TOTAL", 2)
    with pytest.raises(ValueError):
        transfer.unpack(archive(), ("out.txt",))
    with pytest.raises(ValueError):
        transfer.validate_names(tuple(str(i) for i in range(1001)))


def test_failed_snapshot_cleans_up(session):
    control, backend, _, _ = session
    backend.transfer_archive.side_effect = [b"", archive("input.txt")]
    with pytest.raises(ValueError, match="verification"):
        control.start(("input.txt",))
    backend.destroy.assert_called_once()
    backend.execute.assert_not_called()


def test_cancel_and_inspect(session):
    control, backend, _, _ = session
    control.start(("input.txt",))
    control.inspect()
    control.cancel()
    backend.inspect.assert_called_once()
    backend.cancel.assert_called_once()
    with pytest.raises(PermissionError):
        control.execute(("true",))
    backend.execute.assert_not_called()


def test_agent_cannot_destroy(session):
    control, backend, _, _ = session
    control.start(("input.txt",))
    with pytest.raises(PermissionError):
        with control._authorized(control._request("sandbox.destroy")):
            backend.destroy()
    backend.destroy.assert_not_called()


def test_foreign_handle_denied(session):
    control, backend, _, _ = session
    control.start(("input.txt",))
    request = replace(control._request("sandbox.inspect"), sandbox_id="foreign")
    with pytest.raises(PermissionError):
        with control._authorized(request):
            backend.inspect()
    backend.inspect.assert_not_called()


def test_source_binary_denied(session):
    control, backend, root, _ = session
    (root / "input.txt").write_bytes(b"\0")
    with pytest.raises(ValueError):
        control.start(("input.txt",))
    backend.create_sandbox.assert_not_called()


def test_artifact_digest_change_denied(session):
    control, backend, root, approvals = session
    control.start(("input.txt",))
    backend.transfer_archive.side_effect = None
    backend.transfer_archive.return_value = archive()
    request = control.prepare_artifacts(("out.txt",), "results")
    evidence = approve(control, approvals, request)
    backend.transfer_archive.return_value = archive().replace(b"ok!", b"bad")
    control.prepare_artifacts(("out.txt",), "results")
    with pytest.raises(PermissionError):
        control.apply(evidence)
    assert not (root / "results").exists()


def test_no_approval_no_write(session):
    control, backend, root, _ = session
    control.start(("input.txt",))
    backend.transfer_archive.side_effect = None
    backend.transfer_archive.return_value = archive()
    control.prepare_artifacts(("out.txt",), "results")
    with pytest.raises(PermissionError):
        control.apply(None)
    assert not (root / "results").exists()


def test_poc17_existing_destination(tmp_path):
    (tmp_path / "Results").mkdir()
    with pytest.raises(FileExistsError):
        transfer.publish(tmp_path, "results", {"x": b"ok"})
    assert not list((tmp_path / "Results").iterdir())


def test_poc17_parent_link(tmp_path):
    (tmp_path / "dir").symlink_to(tmp_path.parent, target_is_directory=True)
    with pytest.raises(ValueError, match="Link"):
        transfer.snapshot(tmp_path, ("dir/input",), 1000)


def test_cross_task_binding(session):
    control, backend, _, _ = session
    control.start(("input.txt",))
    request = replace(control._request("sandbox.inspect"), task_id="another-task")
    with pytest.raises(PermissionError):
        with control._authorized(request):
            backend.inspect()
    backend.inspect.assert_not_called()


def test_corrupt_audit_denies_before_creation(session):
    control, backend, _, _ = session
    control._gateway._audit._corrupted = True
    with pytest.raises(PermissionError):
        control.start(("input.txt",))
    backend.create_sandbox.assert_not_called()


def test_untracked_source_denied(session):
    control, backend, root, _ = session
    (root / "private.txt").write_text("untracked")
    with pytest.raises(InvalidTargetRepositoryError):
        control.start(("private.txt",))
    backend.create_sandbox.assert_not_called()


def test_worktree_cannot_be_rebound(session):
    control, _, root, _ = session
    control.start(("input.txt",))
    with pytest.raises(InvalidTargetRepositoryError):
        control._manager.bind_sandbox(str(root), "other")


@pytest.mark.docker
@pytest.mark.skipif(os.getenv("VISHWAKARMA_DOCKER_TEST") != "1", reason="Docker opt-in")
def test_real_governed_round_trip(session):
    control, _, root, approvals = session
    control.start(("input.txt",))
    assert control.execute(("cp", "input.txt", "out.txt")).exit_code == 0
    request = control.prepare_artifacts(("out.txt",), "results")
    control.apply(approve(control, approvals, request))
    assert (root / "results/out.txt").read_bytes() == b"hello"
    assert control.execute(("ln", "-s", "/etc/passwd", "/workspace/link")).exit_code == 0
    with pytest.raises(ValueError):
        control.prepare_artifacts(("link",), "rejected")
    assert not (root / "rejected").exists()
