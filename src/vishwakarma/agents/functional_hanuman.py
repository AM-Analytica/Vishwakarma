"""Functional Hanuman coding agent.

Hanuman owns plan-to-code behavior. Triveni, WorktreeManager, Dharma and the
execution sandbox are injected platform services and remain independently
usable by other agents and workflows.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Callable, Mapping

from .base import AgentResult
from ..dharma.governed_sandbox import GovernedSandbox
from ..sandbox.models import ExecutionResult
from ..triveni.interfaces import LLMGateway, LLMMessage, LLMRequestContext
from ..workspace import Workspace, WorktreeManager


FileMap = dict[str, bytes]
SessionFactory = Callable[[Workspace], GovernedSandbox]
ApprovalProvider = Callable[[GovernedSandbox, object], object | None]


class FunctionalHanumanAgent:
    """Generate, test and publish a bounded implementation in a governed sandbox."""

    _file_pattern = re.compile(
        r"^FILE:\s*(?P<path>[^\r\n]+)\r?\n```[^\r\n]*\r?\n(?P<body>.*?)\r?\n```\s*$",
        re.MULTILINE | re.DOTALL,
    )

    def __init__(
        self,
        gateway: LLMGateway | None,
        worktree_manager: WorktreeManager,
        session_factory: SessionFactory,
        *,
        profile: str = "coding",
        max_corrections: int = 1,
        approval_provider: ApprovalProvider | None = None,
        gateway_factory: Callable[[Workspace], LLMGateway] | None = None,
    ):
        if not hasattr(gateway, "complete"):
            if gateway_factory is None:
                raise TypeError("gateway or gateway_factory must provide LLMGateway")
        if max_corrections < 0:
            raise ValueError("max_corrections must be non-negative")
        self._gateway = gateway
        self._gateway_factory = gateway_factory
        self._manager = worktree_manager
        self._session_factory = session_factory
        self._profile = profile
        self._max_corrections = max_corrections
        self._approval_provider = approval_provider

    def run(self, task: str, context: dict) -> AgentResult:
        if not task or not isinstance(task, str):
            return AgentResult(False, "", "Hanuman requires a non-empty implementation plan")

        workspace: Workspace | None = None
        session: GovernedSandbox | None = None
        stage = "setup"
        try:
            workspace = self._manager.create("hanuman")
            stage = "gateway"
            if self._gateway_factory is not None:
                self._gateway = self._gateway_factory(workspace)
            stage = "session"
            session = self._session_factory(workspace)
            source_files = tuple(context.get("source_files", ()))
            stage = "sandbox-start"
            session.start(source_files)

            stage = "generation"
            files = self._generate(task, context)
            test_command = tuple(context.get("test_command", ("python", "-m", "unittest", "discover", "-v")))
            stage = "sandbox-load"
            session.load_files(files)
            stage = "test-execution"
            result = session.execute(test_command)
            corrections = 0
            while not self._passed(result) and corrections < self._max_corrections:
                corrections += 1
                correction_context = dict(context)
                correction_context["test_failure"] = self._result_text(result)
                correction_context["previous_files"] = tuple(files)
                stage = "correction-generation"
                files = self._generate(task, correction_context, correction=True)
                stage = "correction-load"
                session.load_files(files)
                stage = "correction-execution"
                result = session.execute(test_command)

            if not self._passed(result):
                details = self._result_text(result)
                return AgentResult(
                    False, "", "Generated implementation tests failed",
                    {"test_results": details, "failure_details": details},
                )

            stage = "artifact-preparation"
            artifact_request = session.prepare_artifacts(tuple(files), "generated")
            if self._approval_provider is None:
                details = self._result_text(result)
                return AgentResult(
                    False, "", "Human approval is required to publish generated artifacts",
                    {"artifacts": list(files), "test_results": details,
                     "approval_request": artifact_request},
                )
            print("Proposed artifact changes:")
            for name, content in files.items():
                print(f"--- {name} ---")
                print(content.decode("utf-8", errors="replace")[:4000])
            stage = "artifact-approval"
            evidence = self._approval_provider(session, artifact_request)
            if evidence is None:
                return AgentResult(False, "", "Artifact publication approval was not provided")
            stage = "artifact-application"
            session.apply(evidence)
            details = self._result_text(result)
            return AgentResult(
                True,
                self._report(files, result, workspace, corrections),
                metadata={"artifacts": list(files), "test_results": details,
                          "workspace": workspace.path, "branch": workspace.branch,
                          "target_repo": workspace.target_repo, "corrections": corrections},
            )
        except Exception as exc:
            return AgentResult(
                False, "", f"Hanuman failed at {stage}: {type(exc).__name__}",
                {"failure_details": f"{type(exc).__name__}: {exc} (stage={stage})"},
            )
        finally:
            if session is not None:
                try:
                    session.close()
                except Exception:
                    pass

    def _generate(self, plan: str, context: Mapping, correction: bool = False) -> FileMap:
        instruction = (
            "Correct the generated implementation using the failing test output.\n"
            if correction else
            "Generate the implementation described by the plan.\n"
        )
        prompt = (
            f"{instruction}\nImplementation plan:\n{plan}\n\n"
            f"Project context: {context.get('requirement', '')}\n"
            f"Prior session context (context only): {self._history_text(context.get('history', []))}\n"
            f"Test failure: {context.get('test_failure', '')}\n\n"
            "Return only files in this exact format, one block per file:\n"
            "FILE: relative/path\n```text\nfile contents\n```\n"
            "Prefer Python standard-library unittest for Python projects so the sandbox needs no package install. "
            "Include source files, automated tests and README when requested."
        )
        if self._gateway is None:
            raise RuntimeError("Hanuman gateway is not configured")
        response = self._gateway.complete(
            profile=self._profile,
            messages=[
                LLMMessage(role="system", content="You are Hanuman, a focused coding agent."),
                LLMMessage(role="user", content=prompt),
            ],
            context=LLMRequestContext(
                agent_id="hanuman",
                workflow_id=context.get("workflow_id"),
                correlation_id=context.get("correlation_id"),
            ),
        )
        if not response.content:
            raise ValueError("coding gateway returned empty content")
        files: FileMap = {}
        for match in self._file_pattern.finditer(response.content):
            path = match.group("path").strip()
            if path in files:
                raise ValueError("coding gateway returned a duplicate file")
            files[path] = match.group("body").encode("utf-8")
        if not files:
            raise ValueError("coding gateway returned no file blocks")
        return files

    @staticmethod
    def _history_text(history) -> str:
        return "\n".join(
            f"{item.get('role', 'context')}: {item.get('content', '')}"
            for item in list(history or [])[-20:]
        )[:6000]

    @staticmethod
    def _passed(result: ExecutionResult) -> bool:
        return result.exit_code == 0 and not result.timed_out and not result.oom_killed and not result.cancelled

    @staticmethod
    def _result_text(result: ExecutionResult) -> str:
        output = result.output
        return (output.stdout + b"\n" + output.stderr).decode("utf-8", errors="replace")[-8000:]

    @staticmethod
    def _report(files: FileMap, result: ExecutionResult, workspace: Workspace, corrections: int) -> str:
        return (
            "Hanuman implementation complete\n"
            f"Workspace: {workspace.path}\n"
            f"Artifacts: {', '.join(files)}\n"
            f"Tests: exit {result.exit_code}\n"
            f"Correction attempts: {corrections}"
        )
