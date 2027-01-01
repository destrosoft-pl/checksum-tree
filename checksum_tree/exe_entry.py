"""Entry point for the Windows executable and Explorer context menu."""
from __future__ import annotations

import sys

from checksum_tree.cli import main


def context_arguments(action: str, target: str) -> list[str]:
    commands = {
        "Calculate": ["calculate", target],
        "Verify": ["verify", target],
        "VerifyOlder3": ["verify", target, "--months", "3"],
        "VerifyOlder": ["verify", target, "--months", "6"],
        "Recalculate": ["calculate", target, "--force"],
        "Missing": ["missing", target],
        "Orphaned": ["orphaned", target],
        "Clean": ["clean", target],
        "CalculateFile": ["calculate-file", target],
        "VerifyFile": ["verify-file", target],
    }
    if action not in commands:
        raise ValueError(f"Unknown context menu action: {action}")
    return [*commands[action], "--verbose"]


def run() -> int:
    if len(sys.argv) < 2 or sys.argv[1] != "--context-menu":
        return main()
    result = 2
    try:
        if len(sys.argv) != 4:
            raise ValueError("Expected a context menu action and target")
        action, target = sys.argv[2:]
        arguments = context_arguments(action, target)
        if action in ("Recalculate", "CalculateFile", "Clean"):
            prompt = ("Remove checksum entries for files that no longer exist? [y/N] "
                      if action == "Clean" else
                      "Replace stored checksums with newly calculated values? [y/N] ")
            if input(prompt).strip().lower() != "y":
                print("Cancelled.")
                return 0
        result = main(arguments)
    except (ValueError, EOFError) as exc:
        print(f"Error: {exc}")
    finally:
        try:
            input("Press Enter to close")
        except EOFError:
            pass
    return result


if __name__ == "__main__":
    raise SystemExit(run())
