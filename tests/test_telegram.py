import asyncio
from types import SimpleNamespace

from vishwakarma.telegram import TelegramAdapter
from vishwakarma.veda import VedaStore


class Message:
    def __init__(self, text="", chat_id="chat", user_id="user"):
        self.text = text
        self.chat = SimpleNamespace(id=chat_id)
        self.from_user = SimpleNamespace(id=user_id)
        self.replies = []

    async def reply_text(self, text, **kwargs):
        self.replies.append(text)


def update(text="", chat_id="chat", user_id="user"):
    message = Message(text, chat_id, user_id)
    return SimpleNamespace(message=message, effective_chat=message.chat, effective_user=message.from_user)


def test_unauthorized_chat_rejected(tmp_path):
    adapter = TelegramAdapter(veda=VedaStore(tmp_path / "v.sqlite3"), orchestrator_factory=lambda *args: None, authorized_user_ids={"owner"}, authorized_chat_ids={"chat"})
    event = update("hello", user_id="intruder")
    asyncio.run(adapter.text(event, SimpleNamespace(args=[])))
    assert "Unauthorized" in event.message.replies[0]


def test_chat_mapping_and_requirement_survive_restart(tmp_path):
    db = tmp_path / "v.sqlite3"
    store = VedaStore(db)
    repo = tmp_path / "repo"; repo.mkdir()
    project = store.register_project(repo)
    session = store.create_session(project.project_id)
    store.bind_telegram_chat("chat", "owner", project_id=project.project_id, session_id=session.session_id)
    seen = []

    class Orchestrator:
        def run(self, requirement):
            seen.append(requirement)
            return {"status": "completed", "delivery": {"pr_url": "https://github.test/pr/1"}}

    restarted = VedaStore(db)
    adapter = TelegramAdapter(veda=restarted, orchestrator_factory=lambda project, session, approval: Orchestrator(), authorized_user_ids={"owner"}, authorized_chat_ids={"chat"})
    event = update("Build a calculator", user_id="owner")
    asyncio.run(adapter.text(event, SimpleNamespace(args=[])))
    assert seen == ["Build a calculator"]
    assert "https://github.test/pr/1" in event.message.replies[-1]


def test_approval_callback_binds_chat_and_resolves_once(tmp_path):
    notices = []
    adapter = TelegramAdapter(veda=VedaStore(tmp_path / "v.sqlite3"), orchestrator_factory=lambda *args: None, authorized_user_ids={"owner"}, authorized_chat_ids={"chat"}, approval_notifier=lambda chat, key, request: notices.append(key), approval_evidence_factory=lambda request, chat: "evidence")
    provider = adapter.approval_provider("chat")
    request = SimpleNamespace(task_id="task", correlation_id="digest")
    import threading
    result = []
    thread = threading.Thread(target=lambda: result.append(provider(None, request)))
    thread.start()
    while not notices:
        pass
    query = SimpleNamespace(data=f"approval:approve:{notices[0]}", from_user=SimpleNamespace(id="owner"), message=SimpleNamespace(chat=SimpleNamespace(id="chat")), answer=lambda *args, **kwargs: None)
    async def answer(*args, **kwargs): pass
    query.answer = answer
    asyncio.run(adapter.callback(SimpleNamespace(callback_query=query), SimpleNamespace()))
    thread.join(timeout=2)
    assert result == ["evidence"]
