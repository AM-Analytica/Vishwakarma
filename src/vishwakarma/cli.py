"""CLI entry point for Vishwakarma."""

import argparse

from .agents.maya import MayaAgent
from .agents.llm_maya import LLMMayaAgent
from .agents.triveni_maya import TriveniMayaAgent
from .agents.hanuman import HanumanAgent
from .graph import Brahma
from .triveni import EmbeddedTriveni, ProfileRegistry


def _print_result(result, brahma=None):
    """Print the Brahma orchestration result."""
    print("=== Vishwakarma — Brahma Orchestration ===\n")
    print(f"Requirement:\n  {result['requirement']}\n")
    print(f"Status: {result['status']}\n")
    if result.get("plan"):
        print(f"Maya's Plan:\n{result['plan']}\n")
    if result.get("implementation"):
        print(f"Hanuman's Implementation:\n{result['implementation']}\n")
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
        "--hanuman",
        choices=["mock", "functional"],
        default="mock",
        help="Hanuman coding backend. functional requires --target-repo and governed services.",
    )
    parser.add_argument(
        "--target-repo",
        help="Existing Git repository for functional Hanuman worktree execution.",
    )
    args = parser.parse_args(argv)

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
                hanuman_mode=args.hanuman,
                target_repo=args.target_repo,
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
    if args.hanuman == "functional":
        from .governed import GovernedBrahma
        try:
            brahma = GovernedBrahma().create_orchestrator(
                args.requirement,
                maya_mode="mock" if args.maya == "mock" else "triveni",
                hanuman_mode="functional",
                target_repo=args.target_repo,
                repository_id=args.target_repo or "",
            )
        except Exception as exc:
            return {
                "requirement": args.requirement, "status": "failed",
                "error": f"Functional Hanuman setup failed: {type(exc).__name__}",
                "plan": "", "implementation": "", "failed_agent": "hanuman",
            }
    else:
        brahma = Brahma(design_agent=design_agent, coding_agent=HanumanAgent())
    result = brahma.run(args.requirement)

    print("=== Vishwakarma — Brahma Orchestration ===\n")
    print(f"Requirement:\n  {result['requirement']}\n")
    print(f"Status: {result['status']}\n")
    if result.get("plan"):
        print(f"Maya's Plan:\n{result['plan']}\n")
    if result.get("implementation"):
        print(f"Hanuman's Implementation:\n{result['implementation']}\n")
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
