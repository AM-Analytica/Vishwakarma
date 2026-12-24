"""Deterministic M5.0 Hanuman tests with platform services injected."""

from pathlib import Path
from types import SimpleNamespace

import pytest

from vishwakarma.agents.base import AgentBackend
from vishwakarma.agents.functional_hanuman import FunctionalHanumanAgent
from vishwakarma.dharma.approval import ApprovalManager
from vishwakarma.dharma.audit import AuditLogger
from vishwakarma.dharma.capability import CapabilityIssuer
from vishwakarma.dharma.evaluator import DharmaEvaluator
from vishwakarma.dharma.gateway import DharmaGateway
from vishwakarma.dharma.governed_sandbox import GovernedSandbox
from vishwakarma.dharma.identity import AgentIdentity, IdentityRegistry, RepositoryIdentity
from vishwakarma.dharma.loader import PolicyLoader
from vishwakarma.sandbox.docker_backend import DockerSandboxBackend
from vishwakarma.sandbox.models import SandboxConfig
from vishwakarma.sandbox.models import ExecutionResult, OutputCapture
from vishwakarma.triveni.interfaces import LLMResponse
from vishwakarma.workspace import Workspace


CALCULATOR = """FILE: calculator.py
```python
import argparse

def add(a, b):
    return a + b

def subtract(a, b):
    return a - b

def multiply(a, b):
    return a * b

def divide(a, b):
    if b == 0:
        raise ValueError("cannot divide by zero")
    return a / b

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("operation", choices=("add", "subtract", "multiply", "divide"))
    parser.add_argument("left", type=float)
    parser.add_argument("right", type=float)
    args = parser.parse_args()
    operation = {"add": add, "subtract": subtract, "multiply": multiply, "divide": divide}[args.operation]
    print(operation(args.left, args.right))

if __name__ == "__main__":
    main()
```
FILE: test_calculator.py
```python
import unittest
from calculator import add, subtract, multiply, divide

class CalculatorTests(unittest.TestCase):
    def test_operations(self):
        self.assertEqual(add(2, 3), 5)
        self.assertEqual(subtract(5, 2), 3)
        self.assertEqual(multiply(3, 4), 12)
        self.assertEqual(divide(8, 2), 4)
```
FILE: README.md
```text
# Calculator

An arithmetic command-line calculator library.
```
"""


class FixtureGateway:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def complete(self, profile, messages, context=None):
        self.calls.append((profile, messages, context))
        return LLMResponse(
            content=self.responses.pop(0), profile=profile, model="fixture",
            finish_reason="stop",
        )


class FakeSession:
    def __init__(self, results):
        self.results = list(results)
        self.loaded = []
        self.closed = False
        self.applied = False

    def start(self, sources):
        self.sources = sources

    def load_files(self, files):
        self.loaded.append(files)

    def execute(self, command):
        return self.results.pop(0) if self.results else passed()

    def prepare_artifacts(self, names, destination):
        return SimpleNamespace(names=names, destination=destination)

    def apply(self, evidence):
        self.applied = evidence

    def close(self):
        self.closed = True


def passed():
    return ExecutionResult(0, OutputCapture(b"2 passed\n", b""))


def failed():
    return ExecutionResult(1, OutputCapture(b"", b"assert 4 == 5\n"))


def make_agent(gateway, session, approval=True, corrections=1):
    workspace = Workspace("C:/tmp/hanuman-worktree", "hanuman/test", "C:/tmp/repo")
    manager = SimpleNamespace(create=lambda prefix: workspace)
    provider = (lambda _session, _request: object()) if approval else None
    return FunctionalHanumanAgent(
        gateway=gateway, worktree_manager=manager,
        session_factory=lambda _workspace: session,
        approval_provider=provider, max_corrections=corrections,
    )


def test_functional_hanuman_satisfies_protocol_and_publishes_calculator():
    gateway = FixtureGateway([CALCULATOR])
    session = FakeSession([passed()])
    agent = make_agent(gateway, session)

    result = agent.run("Build a Python calculator", {"requirement": "calculator"})

    assert isinstance(agent, AgentBackend)
    assert result.success is True
    assert set(result.metadata["artifacts"]) == {"calculator.py", "test_calculator.py", "README.md"}
    assert session.applied is not None
    assert session.closed is True
    assert gateway.calls[0][0] == "coding"


def test_functional_hanuman_runs_one_bounded_correction():
    corrected = CALCULATOR.replace("return a / b", "return a / b\n")
    gateway = FixtureGateway([CALCULATOR, corrected])
    session = FakeSession([failed(), passed()])
    agent = make_agent(gateway, session, corrections=1)

    result = agent.run("Build a calculator", {})

    assert result.success is True
    assert result.metadata["corrections"] == 1
    assert len(gateway.calls) == 2
    assert len(session.loaded) == 2


def test_functional_hanuman_requires_human_artifact_approval():
    gateway = FixtureGateway([CALCULATOR])
    session = FakeSession([passed()])
    agent = make_agent(gateway, session, approval=False)

    result = agent.run("Build a calculator", {})

    assert result.success is False
    assert "approval" in result.error.lower()
    assert result.metadata["artifacts"]
    assert session.closed is True


def test_functional_hanuman_rejects_unstructured_model_output():
    gateway = FixtureGateway(["Here is some prose without file blocks."])
    session = FakeSession([passed()])
    agent = make_agent(gateway, session)

    result = agent.run("Build a calculator", {})

    assert result.success is False
    assert "failed" in result.error.lower()
    assert session.loaded == []


@pytest.mark.docker
@pytest.mark.skipif(
    __import__("os").environ.get("VISHWAKARMA_DOCKER_TEST") != "1",
    reason="requires the opt-in ARM64 rootless Docker environment",
)
def test_calculator_demonstration_real_governed_sandbox(tmp_path):
    repo = tmp_path / "calculator-repo"
    repo.mkdir()
    import subprocess
    subprocess.run(["git", "init"], cwd=repo, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.name", "Fixture"], cwd=repo, check=True)
    subprocess.run(["git", "config", "user.email", "fixture@example.org"], cwd=repo, check=True)
    (repo / "README.md").write_text("# Empty calculator target\n")
    subprocess.run(["git", "add", "README.md"], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-m", "initial"], cwd=repo, check=True, capture_output=True)

    manager = __import__("vishwakarma.workspace", fromlist=["WorktreeManager"]).WorktreeManager(
        repo, tmp_path / "worktrees"
    )
    identities = IdentityRegistry()
    identities.register_agent(AgentIdentity("hanuman", autonomy_level=1))
    repository_id = str(repo.resolve())
    identities.register_repository(RepositoryIdentity(repository_id))
    issuer = CapabilityIssuer()
    approvals = ApprovalManager()
    audit = AuditLogger(str(tmp_path / "audit.log"))
    policy = PolicyLoader().load("config/dharma-policy.yaml")
    gateway = DharmaGateway(
        DharmaEvaluator(policy), audit,
        approval_validator=approvals.validate_evidence,
        approval_consumer=approvals.consume,
    )
    backend = DockerSandboxBackend()
    state = {}

    def session_factory(workspace):
        task = identities.create_task("hanuman", repository_id, workspace.path)
        state["task"] = task
        capability = issuer.issue(
            identities.get_agent("hanuman"), task,
            frozenset({"sandbox.create", "sandbox.transfer", "sandbox.execute",
                       "sandbox.inspect", "sandbox.cancel", "sandbox.apply",
                       "code.execute", "file.write"}),
            frozenset({"coding"}), frozenset({"worktree"}),
        )
        return GovernedSandbox(
            gateway=gateway, backend=backend, identities=identities,
            issuer=issuer, capability=capability, manager=manager,
            config=SandboxConfig("conservative", "python:3.12-slim", task.task_id),
        )

    def approve(session, request):
        task = state["task"]
        pending = approvals.request_approval(
            request.agent_id, request.task_id, task.repository_id,
            request.action, request.resource, request.canonical_digest(),
        )
        return approvals.approve(pending.request_id, "fixture-owner")

    agent = FunctionalHanumanAgent(
        gateway=FixtureGateway([CALCULATOR]), worktree_manager=manager,
        session_factory=session_factory, approval_provider=approve,
    )
    result = agent.run(
            "Build a Python command-line calculator with tests and README",
            {"requirement": "calculator", "test_command": ("python", "-m", "unittest", "discover")},
    )
    audit.release()

    assert result.success is True
    workspace = Path(result.metadata["workspace"])
    assert (workspace / "generated" / "calculator.py").exists()
    assert (workspace / "generated" / "test_calculator.py").exists()
    assert not (repo / "generated").exists()
