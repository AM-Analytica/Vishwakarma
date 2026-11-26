"""CLI entry point for Vishwakarma."""

import argparse
import sys

from .agents.maya import MayaAgent
from .agents.hanuman import HanumanAgent
from .graph import Brahma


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
    args = parser.parse_args(argv)

    brahma = Brahma(design_agent=MayaAgent(), coding_agent=HanumanAgent())
    result = brahma.run(args.requirement)

    print("=== Vishwakarma — Brahma Orchestration ===\n")
    print(f"Requirement:\n  {result['requirement']}\n")
    print(f"Maya's Plan:\n{result['plan']}\n")
    print(f"Hanuman's Implementation:\n{result['implementation']}\n")
    print("=== Workflow Complete ===")

    return result


def cli():
    """Console script entry point — calls main and exits cleanly."""
    main()
    return 0


if __name__ == "__main__":
    cli()