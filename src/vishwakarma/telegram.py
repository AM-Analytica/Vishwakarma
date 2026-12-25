"""Independent Telegram communication adapter for the local M7.0 MVP."""

from __future__ import annotations

import asyncio
import os
import threading
import secrets
from dataclasses import dataclass
from typing import Callable

from .veda import VedaStore

try:  # Optional import keeps deterministic tests offline.
    from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
    from telegram.ext import Application, CallbackQueryHandler, CommandHandler, ContextTypes, MessageHandler, filters
except ImportError:  # pragma: no cover - exercised by installation/runtime checks
    Application = None
    CallbackQueryHandler = CommandHandler = MessageHandler = filters = None


@dataclass
class PendingApproval:
    task_id: str
    chat_id: str
    user_id: str
    request: object
    event: threading.Event
    approved: bool | None = None


class TelegramAdapter:
    """Telegram owns transport and authorization, never agent behavior."""

    def __init__(self, *, veda: VedaStore, orchestrator_factory: Callable, token: str | None = None, authorized_user_ids=(), authorized_chat_ids=(), approval_notifier: Callable | None = None, approval_evidence_factory: Callable | None = None):
        self.veda = veda
        self.orchestrator_factory = orchestrator_factory
        self.token = token or os.environ.get("VISHWAKARMA_TELEGRAM_TOKEN")
        self.authorized_user_ids = {str(value) for value in authorized_user_ids}
        self.authorized_chat_ids = {str(value) for value in authorized_chat_ids}
        self.pending: dict[str, PendingApproval] = {}
        self._task_lock = threading.Lock()
        self.approval_notifier = approval_notifier
        self.approval_evidence_factory = approval_evidence_factory

    def authorized(self, user_id, chat_id) -> bool:
        return str(user_id) in self.authorized_user_ids and str(chat_id) in self.authorized_chat_ids

    def _mapping(self, update) -> dict | None:
        return self.veda.telegram_chat(str(update.effective_chat.id))

    async def _guard(self, update) -> bool:
        if self.authorized(getattr(update.effective_user, "id", ""), getattr(update.effective_chat, "id", "")):
            return True
        if getattr(update, "message", None):
            await update.message.reply_text("Unauthorized user or chat.")
        return False

    async def start(self, update, context):
        if await self._guard(update):
            await update.message.reply_text("Vishwakarma ready. Use /projects, /project <id>, /new, or /help.")

    async def help(self, update, context):
        if await self._guard(update):
            await update.message.reply_text("Commands: /projects /project <id> /new /sessions /resume <id> /status")

    async def projects(self, update, context):
        if await self._guard(update):
            rows = self.veda.list_projects()
            await update.message.reply_text("\n".join(f"{p.project_id} — {p.name}" for p in rows) or "No projects registered.")

    async def project(self, update, context):
        if not await self._guard(update): return
        project_id = (context.args or [""])[0]
        try:
            project = self.veda.get_project(project_id)
            session = self.veda.create_session(project.project_id, title="telegram")
            self.veda.bind_telegram_chat(update.effective_chat.id, update.effective_user.id, project_id=project.project_id, session_id=session.session_id)
            await update.message.reply_text(f"Selected {project.name}; session {session.session_id}")
        except (KeyError, ValueError):
            await update.message.reply_text("Unknown project.")

    async def new(self, update, context):
        if not await self._guard(update): return
        mapping = self._mapping(update)
        if not mapping or not mapping.get("project_id"):
            await update.message.reply_text("Select a project first with /project <id>."); return
        session = self.veda.create_session(mapping["project_id"], title="telegram")
        self.veda.bind_telegram_chat(update.effective_chat.id, update.effective_user.id, session_id=session.session_id)
        await update.message.reply_text(f"New session {session.session_id}")

    async def sessions(self, update, context):
        if not await self._guard(update): return
        mapping = self._mapping(update)
        if not mapping or not mapping.get("project_id"):
            await update.message.reply_text("Select a project first."); return
        rows = self.veda.list_sessions(mapping["project_id"])
        await update.message.reply_text("\n".join(f"{s.session_id} — {s.title}" for s in rows) or "No sessions.")

    async def resume(self, update, context):
        if not await self._guard(update): return
        mapping = self._mapping(update); session_id = (context.args or [""])[0]
        try:
            session = self.veda.get_session(session_id)
            if mapping and mapping.get("project_id") and mapping["project_id"] != session.project_id: raise ValueError
            self.veda.bind_telegram_chat(update.effective_chat.id, update.effective_user.id, session_id=session_id)
            await update.message.reply_text(f"Resumed session {session_id}")
        except (KeyError, ValueError):
            await update.message.reply_text("Session is unknown or belongs to another project.")

    async def status(self, update, context):
        if await self._guard(update):
            mapping = self._mapping(update)
            await update.message.reply_text(f"Session: {mapping.get('session_id') if mapping else 'none'}")

    async def text(self, update, context):
        if not await self._guard(update): return
        mapping = self._mapping(update)
        if not mapping or not mapping.get("session_id"):
            await update.message.reply_text("Select a project and session first."); return
        if not self._task_lock.acquire(blocking=False):
            await update.message.reply_text("Another development task is active; please wait."); return
        try:
            await update.message.reply_text("Requirement received; Maya and Vishnu are working.")
            result = await asyncio.to_thread(self._run, update.message.text, mapping, str(update.effective_chat.id), str(update.effective_user.id))
            await update.message.reply_text(self._result_text(result))
        finally:
            self._task_lock.release()

    def _run(self, requirement, mapping, chat_id, user_id):
        project = self.veda.get_project(mapping["project_id"])
        session = self.veda.get_session(mapping["session_id"])
        if session.project_id != project.project_id:
            raise ValueError("chat session/project mismatch")
        orchestrator = self.orchestrator_factory(project, session, self.approval_provider(chat_id, user_id))
        return orchestrator.run(requirement)

    def approval_provider(self, chat_id: str, user_id: str):
        def provide(_session, request):
            key = secrets.token_urlsafe(6)
            pending = PendingApproval(request.task_id or "", str(chat_id), str(user_id), request, threading.Event())
            self.pending[key] = pending
            if self.approval_notifier:
                self.approval_notifier(str(chat_id), key, request)
            if not pending.event.wait(timeout=300):
                self.pending.pop(key, None)
                return None
            self.pending.pop(key, None)
            if not pending.approved or not self.approval_evidence_factory:
                return None
            return self.approval_evidence_factory(request, str(chat_id), str(user_id))
        return provide

    async def callback(self, update, context):
        query = update.callback_query
        if not self.authorized(getattr(query.from_user, "id", ""), getattr(query.message.chat, "id", "")):
            await query.answer("Unauthorized", show_alert=True); return
        callback_data = query.data or ""
        approved = callback_data.startswith("a:")
        key = callback_data[2:] if callback_data[:2] in {"a:", "r:"} else callback_data
        pending = self.pending.get(key)
        if not pending or pending.chat_id != str(query.message.chat.id) or pending.user_id != str(query.from_user.id):
            await query.answer("Approval expired or mismatched", show_alert=True); return
        pending.approved = approved
        pending.event.set()
        await query.answer("Approved" if pending.approved else "Rejected")

    @staticmethod
    def approval_markup(key: str):
        if InlineKeyboardMarkup is None:
            return None
        return InlineKeyboardMarkup([[InlineKeyboardButton("Approve", callback_data=f"a:{key}"), InlineKeyboardButton("Reject", callback_data=f"r:{key}")]])

    @staticmethod
    def _result_text(result) -> str:
        delivery = result.get("delivery") or {}
        return f"Status: {result.get('status')}\n" + (f"PR: {delivery.get('pr_url')}" if delivery.get("pr_url") else result.get("error", "Completed."))

    def run_polling(self):
        if Application is None:
            raise RuntimeError("python-telegram-bot is not installed")
        if not self.token or not self.authorized_user_ids or not self.authorized_chat_ids:
            raise RuntimeError("Telegram token and authorized user/chat IDs are required")
        app = Application.builder().token(self.token).build()
        self._application = app
        async def post_init(application):
            self._loop = asyncio.get_running_loop()
            if self.approval_notifier is None:
                def review_message(request):
                    task = getattr(request, "task_id", None) or "unknown"
                    digest = getattr(request, "correlation_id", None) or "unknown"
                    destination = getattr(request, "ref", None) or getattr(request, "resource_path", None) or "worktree"
                    return (
                        "Artifact review required before publication.\n"
                        f"Task: {task}\nDigest: {digest}\nDestination: {destination}\n"
                        "Review the generated files and choose Approve or Reject."
                    )
                self.approval_notifier = lambda chat, key, request: asyncio.run_coroutine_threadsafe(
                    application.bot.send_message(chat_id=chat, text=review_message(request), reply_markup=self.approval_markup(key)), self._loop
                )
        app.post_init = post_init
        app.add_handler(CommandHandler("start", self.start)); app.add_handler(CommandHandler("help", self.help))
        app.add_handler(CommandHandler("projects", self.projects)); app.add_handler(CommandHandler("project", self.project))
        app.add_handler(CommandHandler("new", self.new)); app.add_handler(CommandHandler("sessions", self.sessions))
        app.add_handler(CommandHandler("resume", self.resume)); app.add_handler(CommandHandler("status", self.status))
        app.add_handler(CallbackQueryHandler(self.callback))
        app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, self.text))
        app.run_polling()
