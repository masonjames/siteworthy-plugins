#!/usr/bin/env python3
"""Antigravity SessionStart hook: bounded read-only Siteworthy status summary.

Reuses claude/summary.py (10 s deadline, 64 KiB cap, process-group cleanup,
closed allowlist) and emits Antigravity's SessionStart JSON contract on stdout.
It prints the same start lines as Claude Code's `--start`: the first-run
lines when no connection is set up, and what Figaro remembers (issue #968).
"""
import contextlib
import importlib.util
import io
import json
import os
import sys

sys.dont_write_bytecode = True

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_SPEC = importlib.util.spec_from_file_location(
    "siteworthy_summary", os.path.join(ROOT, "claude", "summary.py")
)
summary = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(summary)


def run_summary():
    """Return the bounded start lines, as `siteworthy-mcp --start` prints them."""
    buffer = io.StringIO()
    with contextlib.redirect_stdout(buffer):
        summary.start(update=summary.ANTIGRAVITY_UPDATE, memory=True)
    return buffer.getvalue().strip()


def hook_output(text):
    """Encode the Antigravity SessionStart response JSON."""
    if not text:
        return {}
    return {
        "injectSteps": [
            {
                "systemMessage": {
                    "systemMessage": text,
                }
            }
        ]
    }


def main():
    try:
        text = run_summary()
    except (summary.Interrupted, KeyboardInterrupt):
        return 0
    print(json.dumps(hook_output(text), ensure_ascii=False))
    return 0


if __name__ == "__main__":
    try:
        status = main()
        sys.stdout.flush()
    except (BrokenPipeError, KeyboardInterrupt):
        with open(os.devnull, "w") as sink:
            os.dup2(sink.fileno(), sys.stdout.fileno())
        sys.exit(0)
    sys.exit(status)
