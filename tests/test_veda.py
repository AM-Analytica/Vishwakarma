from vishwakarma.veda import VedaStore
from vishwakarma.cli import main
from vishwakarma.graph import Brahma
from vishwakarma.agents.base import AgentResult
from vishwakarma.agents.triveni_maya import TriveniMayaAgent
from vishwakarma.triveni.interfaces import LLMResponse
import pytest


def test_projects_sessions_and_history_persist_across_store_restart(tmp_path):
    db = tmp_path / "veda.sqlite3"
    first = VedaStore(db)
    repo = tmp_path / "repo-a"
    repo.mkdir()
    project = first.register_project(repo, name="A")
    session = first.create_session(project.project_id, title="build")
    first.append_message(session.session_id, "user", "Build a calculator")
    first.record_task(session.session_id, requirement="Build a calculator", status="completed", plan="plan", implementation="code", test_results="pass", pr_url="https://example/pr/1")

    second = VedaStore(db)
    assert second.get_session(session.session_id).project_id == project.project_id
    assert second.history(session.session_id)[0]["content"] == "Build a calculator"
    assert second.list_tasks(session.session_id)[0].pr_url.endswith("/1")


def test_project_context_isolation_and_secret_redaction(tmp_path):
    db = tmp_path / "veda.sqlite3"
    store = VedaStore(db)
    repo_a = tmp_path / "a"; repo_a.mkdir()
    repo_b = tmp_path / "b"; repo_b.mkdir()
    a = store.register_project(repo_a)
    b = store.register_project(repo_b)
    sa = store.create_session(a.project_id)
    sb = store.create_session(b.project_id)
    store.append_message(sa.session_id, "user", "token=do-not-persist")
    store.append_message(sb.session_id, "user", "private project B")
    assert "do-not-persist" not in store.history(sa.session_id)[0]["content"]
    assert store.history(sa.session_id)[0]["content"] != store.history(sb.session_id)[0]["content"]


def test_cli_project_and_session_lifecycle(tmp_path, capsys):
    db = tmp_path / "veda.sqlite3"
    repo = tmp_path / "repo"; repo.mkdir()
    main(["--veda-db", str(db), "--veda-action", "project-create", "--target-repo", str(repo), "--project-name", "demo"])
    project_id = VedaStore(db).list_projects()[0].project_id
    main(["--veda-db", str(db), "--veda-action", "session-create", "--project-id", project_id])
    assert "Session:" in capsys.readouterr().out


def test_resumed_session_history_reaches_both_agents_after_restart(tmp_path):
    db = tmp_path / "veda.sqlite3"
    repo = tmp_path / "repo"; repo.mkdir()
    first = VedaStore(db)
    project = first.register_project(repo)
    session = first.create_session(project.project_id)
    first.append_message(session.session_id, "user", "Use the division policy from the previous task")
    restarted = VedaStore(db)
    seen = []

    class Capture:
        def run(self, task, context):
            seen.append(context.get("history", []))
            return AgentResult(True, "result")

    result = Brahma(Capture(), Capture(), veda=restarted, session_id=session.session_id).run("Continue the policy work")
    assert result["status"] == "completed"
    assert any("division policy" in item["content"] for item in seen[0])
    assert any("division policy" in item["content"] for item in seen[1])


def test_cli_rejects_cross_project_session_target(tmp_path):
    db = tmp_path / "veda.sqlite3"
    a = tmp_path / "a"; a.mkdir()
    b = tmp_path / "b"; b.mkdir()
    store = VedaStore(db)
    project = store.register_project(a)
    session = store.create_session(project.project_id)
    with pytest.raises(SystemExit):
        main(["--veda-db", str(db), "--session-id", session.session_id, "--target-repo", str(b), "follow up"])


def test_triveni_request_contains_bounded_history():
    seen = []

    class Gateway:
        def complete(self, *, profile, messages, context):
            seen.append(messages[-1].content)
            return LLMResponse(content="plan", profile=profile, model="fixture")

    result = TriveniMayaAgent(Gateway()).run("follow up", {"history": [{"role": "user", "content": "prior decision"}]})
    assert result.success is True
    assert "prior decision" in seen[0]
