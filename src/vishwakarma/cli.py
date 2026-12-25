"""CLI entry point for Vishwakarma."""

import argparse
import os

from .agents.maya import MayaAgent
from .agents.llm_maya import LLMMayaAgent
from .agents.triveni_maya import TriveniMayaAgent
from .agents.vishnu import VishnuAgent
from .graph import Brahma
from .triveni import EmbeddedTriveni, ProfileRegistry
from .veda import VedaStore


def _print_result(result, brahma=None):
    """Print the Brahma orchestration result."""
    print("=== Vishwakarma — Brahma Orchestration ===\n")
    print(f"Requirement:\n  {result['requirement']}\n")
    print(f"Status: {result['status']}\n")
    if result.get("plan"):
        print(f"Maya's Plan:\n{result['plan']}\n")
    if result.get("implementation"):
        print(f"Vishnu's Implementation:\n{result['implementation']}\n")
    if result.get("error"):
        print(f"Error: {result['error']}\n")
    if result.get("delivery"):
        delivery = result["delivery"]
        print(f"Delivery: {delivery.get('status', 'unknown')}\n")
        if delivery.get("pr_url"):
            print(f"Pull request: {delivery['pr_url']}\n")
        if delivery.get("commit_sha"):
            print(f"Commit: {delivery['commit_sha']}\n")
    print("=== Workflow Complete ===")


def main(argv=None):
    """Run the Vishwakarma CLI.

    Args:
        argv: Optional argument list. Defaults to sys.argv[1:].

    Returns:
        The final WorkflowState dict.
    """
    parser = argparse.ArgumentParser(
        prog="vishwakarma",
        description="Vishwakarma — Sankalp se srishti. Ideas to inception.",
    )
    parser.add_argument(
        "requirement",
        nargs="?",
        help="The requirement to process through the Brahma orchestrator.",
    )
    parser.add_argument(
        "--maya",
        choices=["mock", "llm", "triveni"],
        default="mock",
        help="Maya design agent backend: mock (default), llm (legacy direct-provider, "
             "deprecated, requires --dev-mode), or triveni (governed, default for "
             "LLM-backed execution).",
    )
    parser.add_argument(
        "--dev-mode",
        action="store_true",
        default=False,
        help="Enable development mode (required for --maya llm legacy direct-provider).",
    )
    parser.add_argument(
        "--governed",
        action="store_true",
        default=False,
        help="Enable governed execution with Dharma enforcement.",
    )
    parser.add_argument(
        "--vishnu",
        choices=["mock", "functional"],
        default="mock",
        help="Vishnu coding backend. functional requires --target-repo and governed services.",
    )
    parser.add_argument(
        "--target-repo",
        help="Existing Git repository for functional Vishnu worktree execution.",
    )
    parser.add_argument("--veda-db", default=".vishwakarma/veda.sqlite3", help="SQLite database for projects and sessions.")
    parser.add_argument("--veda-action", choices=["project-create", "project-list", "session-create", "session-list", "session-resume"], help="Manage persistent Veda projects/sessions.")
    parser.add_argument("--project-id")
    parser.add_argument("--session-id")
    parser.add_argument("--project-name", default="")
    parser.add_argument("--telegram-action", choices=["start", "stop"], help="Start or stop the local Telegram long-polling bot.")
    parser.add_argument("--telegram-maya", choices=["mock", "triveni"], default="mock", help="Maya mode for Telegram tasks; triveni enables governed real-model inference.")
    args = parser.parse_args(argv)

    if args.telegram_action:
        pid_file = os.path.join(os.path.dirname(args.veda_db), "telegram.pid")
        if args.telegram_action == "stop":
            try:
                pid = int(open(pid_file, encoding="utf-8").read().strip())
                os.kill(pid, 15)
                os.unlink(pid_file)
                print("Telegram bot stopped")
            except (FileNotFoundError, ProcessLookupError, ValueError):
                print("Telegram bot is not running")
            return {"status": "completed", "requirement": "", "plan": "", "implementation": ""}
        from .telegram import TelegramAdapter
        authorized_users = {v for v in os.environ.get("VISHWAKARMA_TELEGRAM_USER_IDS", "").split(",") if v}
        authorized_chats = {v for v in os.environ.get("VISHWAKARMA_TELEGRAM_CHAT_IDS", "").split(",") if v}
        veda_for_bot = VedaStore(args.veda_db)
        governed_bot = None
        def factory(project, session, approval):
            from .governed import GovernedBrahma
            nonlocal governed_bot
            governed_bot = GovernedBrahma()
            def evidence_factory(request, chat_id, user_id):
                task = governed_bot._identity_registry.get_task(request.task_id)
                if task is None:
                    return None
                pending = governed_bot._approval_manager.request_approval(
                    request.agent_id, request.task_id, task.repository_id,
                    request.action, request.resource, request.canonical_digest(),
                )
                return governed_bot._approval_manager.approve(pending.request_id, user_id)
            bot.approval_evidence_factory = evidence_factory
            return governed_bot.create_orchestrator(
                "telegram task", maya_mode=args.telegram_maya, vishnu_mode="functional",
                target_repo=project.repository_path, repository_id=project.repository_path,
                veda=veda_for_bot, session_id=session.session_id, approval_provider=approval,
            )
        bot = TelegramAdapter(veda=veda_for_bot, orchestrator_factory=factory, authorized_user_ids=authorized_users, authorized_chat_ids=authorized_chats)
        os.makedirs(os.path.dirname(pid_file), exist_ok=True)
        with open(pid_file, "w", encoding="utf-8") as handle: handle.write(str(os.getpid()))
        bot.run_polling()
        return {"status": "completed", "requirement": "", "plan": "", "implementation": ""}

    veda = VedaStore(args.veda_db) if (
        args.veda_action or args.project_id or args.session_id or args.veda_db != ".vishwakarma/veda.sqlite3"
    ) else None
    if args.veda_action:
        if args.veda_action == "project-create":
            project = veda.register_project(args.target_repo, name=args.project_name or None)
            print(f"Project: {project.project_id} ({project.name})")
        elif args.veda_action == "project-list":
            for project in veda.list_projects():
                print(f"{project.project_id}\t{project.name}\t{project.repository_path}")
        elif args.veda_action == "session-create":
            session = veda.create_session(args.project_id, title=args.project_name or "conversation")
            print(f"Session: {session.session_id}")
        elif args.veda_action == "session-list":
            for session in veda.list_sessions(args.project_id):
                print(f"{session.session_id}\t{session.title}")
        elif args.veda_action == "session-resume":
            session = veda.get_session(args.session_id)
            print(f"Session: {session.session_id} project={session.project_id}")
            for task in veda.list_tasks(session.session_id):
                print(f"{task.status}\t{task.requirement}\t{task.pr_url}")
        return {"status": "completed", "requirement": "", "plan": "", "implementation": ""}
    if not args.requirement:
        parser.error("requirement is required unless --veda-action is used")

    session_id = args.session_id
    if args.project_id and not session_id:
        if veda is None:
            veda = VedaStore(args.veda_db)
        project = veda.get_project(args.project_id)
        if args.target_repo and str(__import__("pathlib").Path(args.target_repo).resolve()) != project.repository_path:
            parser.error("project does not match --target-repo")
        session_id = veda.create_session(args.project_id).session_id
    if session_id:
        if veda is None:
            veda = VedaStore(args.veda_db)
        session = veda.get_session(session_id)
        if args.project_id and session.project_id != args.project_id:
            parser.error("session does not belong to the selected project")
        project = veda.get_project(session.project_id)
        if args.target_repo and str(__import__("pathlib").Path(args.target_repo).resolve()) != project.repository_path:
            parser.error("session project does not match --target-repo")

    if args.maya == "llm" and not args.dev_mode:
        print("ERROR: --maya llm requires --dev-mode (legacy direct-provider bypass)")
        print("Use --maya triveni for governed LLM inference or --maya mock for development.")
        return {
            "requirement": args.requirement,
            "status": "failed",
            "error": "Legacy direct-provider mode requires --dev-mode",
            "plan": "",
            "implementation": "",
            "failed_agent": "cli",
        }

    if args.maya == "triveni":
        # Governed Triveni is the mandatory path for LLM-backed execution.
        # --governed flag is optional — triveni mode always uses
        # GovernedBrahma with Dharma enforcement.
        from .governed import GovernedBrahma
        from .dharma.exceptions import DharmaError
        try:
            governed = GovernedBrahma()
            brahma = governed.create_orchestrator(
                args.requirement,
                maya_mode="triveni",
                agent_id="maya",
                repository_id="AM-Analytica/Vishwakarma",
                vishnu_mode=args.vishnu,
                target_repo=args.target_repo,
                veda=veda,
                session_id=session_id,
            )
            result = brahma.run(args.requirement)
            _print_result(result, brahma)
            return result
        except DharmaError as e:
            return {
                "requirement": args.requirement,
                "status": "failed",
                "error": str(e),
                "plan": "", "implementation": "",
                "failed_agent": "governed",
            }
    elif args.maya == "llm" and args.dev_mode:
        design_agent = LLMMayaAgent()
    else:
        design_agent = MayaAgent()
    if args.vishnu == "functional":
        from .governed import GovernedBrahma
        try:
            brahma = GovernedBrahma().create_orchestrator(
                args.requirement,
                maya_mode="mock" if args.maya == "mock" else "triveni",
                vishnu_mode="functional",
                target_repo=args.target_repo,
                repository_id=args.target_repo or "",
                veda=veda,
                session_id=session_id,
            )
        except Exception as exc:
            return {
                "requirement": args.requirement, "status": "failed",
                "error": f"Functional Vishnu setup failed: {type(exc).__name__}",
                "plan": "", "implementation": "", "failed_agent": "vishnu",
            }
    else:
        brahma = Brahma(design_agent=design_agent, coding_agent=VishnuAgent(), veda=veda, session_id=session_id)
    result = brahma.run(args.requirement)

    print("=== Vishwakarma — Brahma Orchestration ===\n")
    print(f"Requirement:\n  {result['requirement']}\n")
    print(f"Status: {result['status']}\n")
    if result.get("plan"):
        print(f"Maya's Plan:\n{result['plan']}\n")
    if result.get("implementation"):
        print(f"Vishnu's Implementation:\n{result['implementation']}\n")
    if result.get("error"):
        print(f"Error: {result['error']}\n")
    if result.get("delivery"):
        delivery = result["delivery"]
        print(f"Delivery: {delivery.get('status', 'unknown')}\n")
        if delivery.get("pr_url"):
            print(f"Pull request: {delivery['pr_url']}\n")
        if delivery.get("commit_sha"):
            print(f"Commit: {delivery['commit_sha']}\n")
    usage = getattr(design_agent, "last_usage", None)
    if usage:
        if isinstance(usage, dict):
            print(
                f"Token usage: {usage['prompt_tokens']} input, "
                f"{usage['completion_tokens']} output, "
                f"{usage['total_tokens']} total\n"
            )
        elif hasattr(usage, "total_tokens"):
            print(
                f"Token usage: {usage.input_tokens} input, "
                f"{usage.output_tokens} output, "
                f"{usage.total_tokens} total\n"
            )
    print("=== Workflow Complete ===")

    return result


def cli(argv=None):
    """Console script entry point — calls main and exits with status.

    Args:
        argv: Optional argument list. Defaults to sys.argv[1:].
    """
    result = main(argv)
    if result.get("status") == "failed":
        return 1
    return 0


if __name__ == "__main__":
    cli()
