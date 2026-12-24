"""Trusted orchestration entry point. Agents receive results, never backend handles."""
import hashlib
import json
from contextlib import contextmanager
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path

from ..sandbox.interfaces import ExecutionSandbox
from ..sandbox.models import ExecutionRequest, SandboxConfig
from ..sandbox.profiles import get_profile
from ..sandbox.transfer import archive_files, publish, safe_name, snapshot, unpack, validate_names
from ..workspace import WorktreeManager
from .capability import Capability, CapabilityIssuer
from .gateway import DharmaGateway
from .identity import IdentityRegistry
from .interfaces import ApprovalEvidence, AuthorizationRequest, PolicyContext


class GovernedSandbox:
    """One trusted session per task, with exclusive ownership of its worktree."""

    def __init__(self, *, gateway: DharmaGateway, backend: ExecutionSandbox,
                 identities: IdentityRegistry, issuer: CapabilityIssuer,
                 capability: Capability, manager: WorktreeManager,
                 config: SandboxConfig):
        self._gateway = gateway
        self._backend = backend
        self._identities = identities
        self._issuer = issuer
        self._cap = capability
        self._manager = manager
        self._config = config
        self._task = identities.get_task(capability.task_id)
        self._handle = None
        self._started = False
        self._pending = None
        self._cancelled = False
        if not self._task or self._task.task_id != config.task_id or self._task.agent_id == "control_plane":
            raise PermissionError("Unknown or mismatched task")

    def _request(self, action, **fields):
        return AuthorizationRequest(
            action=action, agent_id=self._task.agent_id, resource="worktree",
            resource_path=self._task.workspace_root, task_id=self._task.task_id,
            workflow_id=self._task.workflow_id,
            sandbox_id=self._handle.sandbox_id if self._handle else None, **fields,
        )

    @contextmanager
    def _authorized(self, request):
        task = self._task
        cleanup = request.action == "sandbox.destroy"
        repo = self._identities.get_repository(task.repository_id)
        agent = self._identities.get_agent(task.agent_id)
        valid = bool(repo and agent and task.agent_id == self._cap.agent_id
                     and task.repository_id == self._cap.repository_id
                     and self._identities.get_task(task.task_id) == task
                     and datetime.fromisoformat(task.expires_at) > datetime.now(timezone.utc)
                     and self._issuer.validate(self._cap)
                     and self._cap.permits_resource("worktree"))
        actions = self._cap.permitted_actions if valid else frozenset()
        if "code.execute" not in actions:
            actions = actions - {"sandbox.execute"}
        if "file.write" not in actions:
            actions = actions - {"sandbox.apply"}
        if cleanup:
            actions = frozenset({"sandbox.destroy"})
        autonomy = min(repo.max_autonomy, agent.autonomy_level) if valid else 0
        context = PolicyContext(
            repository_id=task.repository_id, task_id=task.task_id,
            workspace_root=task.workspace_root,
            repo_max_autonomy=3 if cleanup else autonomy,
            sandbox_id=self._handle.sandbox_id if self._handle else None,
            sandbox_agent="control_plane" if cleanup else task.agent_id,
            sandbox_actions=actions,
        )
        if self._cancelled and not cleanup:
            context = replace(context, sandbox_actions=frozenset())
        if not self._gateway.authorize(request, context).allowed:
            raise PermissionError("Sandbox authorization denied")
        try:
            if not cleanup:
                workspace = self._manager.verify_workspace(task.workspace_root)
                if Path(workspace.target_repo) != Path(task.repository_id):
                    raise PermissionError("Repository binding mismatch")
                self._manager.bind_sandbox(task.workspace_root, task.task_id)
            yield
        except Exception:
            self._gateway.record_outcome(request, "failed")
            raise
        self._gateway.record_outcome(request, "completed")

    def start(self, sources: tuple[str, ...]):
        if self._started:
            raise RuntimeError("Session already started")
        self._started = True
        try:
            with self._authorized(self._request("sandbox.create")):
                profile = get_profile(self._config.profile_name)
                if sources:
                    validate_names(sources)
                    self._manager.verify_sources(self._task.workspace_root, sources)
                    data = snapshot(Path(self._task.workspace_root), sources, profile.workspace_tmpfs_bytes)
                else:
                    data = None
                self._handle = self._backend.create_sandbox(self._config)
                if self._handle.task_id != self._task.task_id:
                    self._handle = None
                    raise PermissionError("Invalid sandbox owner")
                if sources:
                    self._backend.transfer_archive(self._handle, sources, data)
                    restored = self._backend.transfer_archive(self._handle, sources)
                    if unpack(restored, sources) != unpack(data, sources):
                        raise ValueError("Source verification failed")
        except Exception:
            self.close()
            raise

    def execute(self, command: tuple[str, ...]):
        if not isinstance(command, tuple) or not command or not all(isinstance(x, str) and x for x in command):
            raise ValueError("Expected nonempty command arguments")
        self._pending = None
        argv = json.dumps(command)
        with self._authorized(self._request("sandbox.execute", command=argv)):
            with self._authorized(self._request("code.execute", command=argv)):
                result = self._backend.execute(self._handle, ExecutionRequest(command))
                if result.exit_code or result.timed_out or result.oom_killed or result.cancelled:
                    self._gateway.record_outcome(self._request("sandbox.execute"), "execution_failed")
                return result

    def load_files(self, files: dict[str, bytes]) -> None:
        """Load generated files into the isolated sandbox through Dharma."""
        names = tuple(files)
        validate_names(names)
        data = archive_files(files)
        digest = hashlib.sha256(data).hexdigest()
        with self._authorized(self._request("sandbox.transfer", correlation_id=digest)):
            self._backend.transfer_archive(self._handle, names, data)

    def inspect(self):
        with self._authorized(self._request("sandbox.inspect")):
            return self._backend.inspect(self._handle)

    def cancel(self):
        self._pending = None
        with self._authorized(self._request("sandbox.cancel")):
            self._cancelled = True
            self._backend.cancel(self._handle)

    def prepare_artifacts(self, names: tuple[str, ...], destination: str) -> AuthorizationRequest:
        """Return the exact request for human approval, retaining validated bytes privately."""
        self._pending = None
        with self._authorized(self._request("sandbox.inspect")):
            validate_names(names)
            if "/" in safe_name(destination):
                raise ValueError("Invalid destination")
            data = self._backend.transfer_archive(self._handle, names)
            files = unpack(data, names)
            digest = hashlib.sha256(data).hexdigest()
            request = self._request("sandbox.apply", correlation_id=digest, ref=destination)
            self._pending = (request, files)
            return request

    def apply(self, evidence: ApprovalEvidence):
        if self._pending is None:
            raise PermissionError("No prepared batch")
        request, files = self._pending
        self._pending = None
        with self._authorized(self._request("file.write", ref=request.ref)):
            with self._authorized(replace(request, approval_evidence=evidence)):
                publish(Path(self._task.workspace_root), request.ref, files)

    def close(self):
        self._pending = None
        if self._handle is not None:
            request = replace(self._request("sandbox.destroy"), agent_id="control_plane")
            with self._authorized(request):
                self._backend.destroy(self._handle)
                self._handle = None
