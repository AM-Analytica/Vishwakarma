"""Small, independent SQLite persistence service for project context."""

from __future__ import annotations

import json
import re
import sqlite3
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path


_SECRET = re.compile(r"(?i)(api[_-]?key|token|password|secret|authorization)\s*[:=]\s*[^\s,;]+")


def _safe(value: str) -> str:
    """Redact credential-shaped values before persistence."""
    return _SECRET.sub(lambda m: m.group(1) + "=[REDACTED]", str(value))


def _safe_json(value):
    if isinstance(value, dict):
        return {str(k): _safe_json(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_safe_json(v) for v in value]
    if isinstance(value, str):
        return _safe(value)
    return value


@dataclass(frozen=True)
class Project:
    project_id: str
    name: str
    repository_path: str
    context: dict


@dataclass(frozen=True)
class Session:
    session_id: str
    project_id: str
    title: str
    created_at: str


@dataclass(frozen=True)
class TaskRecord:
    task_id: str
    session_id: str
    requirement: str
    status: str
    plan: str
    implementation: str
    test_results: str
    pr_url: str
    created_at: str


class VedaStore:
    """Reusable SQLite-backed memory; stored content is context, never authority."""

    def __init__(self, database: str | Path):
        self.database = str(Path(database).expanduser())
        Path(self.database).parent.mkdir(parents=True, exist_ok=True)
        self._initialize()

    def _connect(self):
        connection = sqlite3.connect(self.database)
        connection.row_factory = sqlite3.Row
        return connection

    def _initialize(self):
        with self._connect() as db:
            db.executescript("""
            CREATE TABLE IF NOT EXISTS projects (
                project_id TEXT PRIMARY KEY, name TEXT NOT NULL,
                repository_path TEXT NOT NULL UNIQUE, context_json TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS sessions (
                session_id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(project_id),
                title TEXT NOT NULL, created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS messages (
                message_id INTEGER PRIMARY KEY AUTOINCREMENT, session_id TEXT NOT NULL REFERENCES sessions(session_id),
                role TEXT NOT NULL, content TEXT NOT NULL, created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS tasks (
                task_id TEXT PRIMARY KEY, session_id TEXT NOT NULL REFERENCES sessions(session_id),
                requirement TEXT NOT NULL, status TEXT NOT NULL, plan TEXT NOT NULL,
                implementation TEXT NOT NULL, test_results TEXT NOT NULL, pr_url TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS telegram_chats (
                chat_id TEXT PRIMARY KEY, user_id TEXT NOT NULL,
                project_id TEXT REFERENCES projects(project_id),
                session_id TEXT REFERENCES sessions(session_id), updated_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS messages_session ON messages(session_id, message_id);
            """)

    @staticmethod
    def _now() -> str:
        return datetime.now(timezone.utc).isoformat()

    def register_project(self, repository_path: str | Path, *, name: str | None = None, context: dict | None = None) -> Project:
        path = str(Path(repository_path).resolve())
        project_id = str(uuid.uuid4())
        with self._connect() as db:
            row = db.execute("SELECT * FROM projects WHERE repository_path=?", (path,)).fetchone()
            if row:
                return Project(row["project_id"], row["name"], row["repository_path"], json.loads(row["context_json"]))
            clean_context = _safe_json(context or {})
            db.execute("INSERT INTO projects VALUES (?,?,?,?)", (project_id, name or Path(path).name, path, json.dumps(clean_context)))
        return Project(project_id, name or Path(path).name, path, clean_context)

    def list_projects(self) -> list[Project]:
        with self._connect() as db:
            rows = db.execute("SELECT * FROM projects ORDER BY name").fetchall()
        return [Project(r["project_id"], r["name"], r["repository_path"], json.loads(r["context_json"])) for r in rows]

    def get_project(self, project_id: str) -> Project:
        with self._connect() as db:
            row = db.execute("SELECT * FROM projects WHERE project_id=?", (project_id,)).fetchone()
        if not row:
            raise KeyError(f"unknown project: {project_id}")
        return Project(row["project_id"], row["name"], row["repository_path"], json.loads(row["context_json"]))

    def create_session(self, project_id: str, *, title: str = "conversation") -> Session:
        self.get_project(project_id)
        session = Session(str(uuid.uuid4()), project_id, title, self._now())
        with self._connect() as db:
            db.execute("INSERT INTO sessions VALUES (?,?,?,?)", (session.session_id, project_id, title, session.created_at))
        return session

    def list_sessions(self, project_id: str) -> list[Session]:
        self.get_project(project_id)
        with self._connect() as db:
            rows = db.execute("SELECT * FROM sessions WHERE project_id=? ORDER BY created_at", (project_id,)).fetchall()
        return [Session(r["session_id"], r["project_id"], r["title"], r["created_at"]) for r in rows]

    def get_session(self, session_id: str) -> Session:
        with self._connect() as db:
            row = db.execute("SELECT * FROM sessions WHERE session_id=?", (session_id,)).fetchone()
        if not row:
            raise KeyError(f"unknown session: {session_id}")
        return Session(row["session_id"], row["project_id"], row["title"], row["created_at"])

    def append_message(self, session_id: str, role: str, content: str) -> None:
        self.get_session(session_id)
        with self._connect() as db:
            db.execute("INSERT INTO messages(session_id,role,content,created_at) VALUES (?,?,?,?)", (session_id, role, _safe(content), self._now()))

    def history(self, session_id: str, limit: int = 20) -> list[dict[str, str]]:
        self.get_session(session_id)
        with self._connect() as db:
            rows = db.execute("SELECT role,content FROM messages WHERE session_id=? ORDER BY message_id DESC LIMIT ?", (session_id, max(1, min(limit, 100)))).fetchall()
        return [{"role": r["role"], "content": r["content"]} for r in reversed(rows)]

    def record_task(self, session_id: str, *, requirement: str, status: str, plan: str = "", implementation: str = "", test_results: str = "", pr_url: str = "") -> TaskRecord:
        self.get_session(session_id)
        task = TaskRecord(str(uuid.uuid4()), session_id, _safe(requirement), status, _safe(plan), _safe(implementation), _safe(test_results), _safe(pr_url), self._now())
        with self._connect() as db:
            db.execute("INSERT INTO tasks VALUES (?,?,?,?,?,?,?,?,?)", tuple(task.__dict__.values()))
        return task

    def list_tasks(self, session_id: str) -> list[TaskRecord]:
        self.get_session(session_id)
        with self._connect() as db:
            rows = db.execute("SELECT * FROM tasks WHERE session_id=? ORDER BY created_at", (session_id,)).fetchall()
        return [TaskRecord(*[r[k] for k in ("task_id", "session_id", "requirement", "status", "plan", "implementation", "test_results", "pr_url", "created_at")]) for r in rows]

    def bind_telegram_chat(self, chat_id: str, user_id: str, *, project_id: str | None = None, session_id: str | None = None) -> None:
        if project_id:
            self.get_project(project_id)
        if session_id:
            session = self.get_session(session_id)
            if project_id and session.project_id != project_id:
                raise ValueError("session does not belong to project")
            project_id = session.project_id
        with self._connect() as db:
            db.execute("INSERT INTO telegram_chats VALUES (?,?,?,?,?) ON CONFLICT(chat_id) DO UPDATE SET user_id=excluded.user_id, project_id=excluded.project_id, session_id=excluded.session_id, updated_at=excluded.updated_at", (str(chat_id), str(user_id), project_id, session_id, self._now()))

    def telegram_chat(self, chat_id: str) -> dict | None:
        with self._connect() as db:
            row = db.execute("SELECT * FROM telegram_chats WHERE chat_id=?", (str(chat_id),)).fetchone()
        return dict(row) if row else None
