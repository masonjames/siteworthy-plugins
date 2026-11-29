#!/usr/bin/env python3
"""Fixed decisions for Siteworthy snapshot readers; no shell classification."""

import json
import sys

PREFIX = "mcp__plugin_siteworthy_siteworthy__"
TOOLS = frozenset((
    "server_overview", "container_list", "image_list", "volume_list",
    "network_list", "dokploy_projects", "inventory_freshness", "host_packages",
    "care_status", "selected_operation",
))
N6C_CARE_EVENTS = "care_events"
N6C_CURSOR_MAX = 4096
MAX_INPUT = 64 * 1024


def decision(permission, reason):
    print(json.dumps({"hookSpecificOutput": {
        "hookEventName": "PreToolUse",
        "permissionDecision": permission,
        "permissionDecisionReason": reason,
    }}))


def invalid_constant(value):
    raise ValueError("non-JSON constant")


def main():
    # One sentinel byte detects oversize input without reading the whole stream.
    raw = sys.stdin.buffer.read(MAX_INPUT + 1)
    if len(raw) > MAX_INPUT:
        decision("deny", "oversize hook input")
        return
    try:
        event = json.loads(raw, parse_constant=invalid_constant)
    except (ValueError, UnicodeError, RecursionError):
        decision("deny", "malformed hook input")
        return
    if not isinstance(event, dict):
        decision("deny", "malformed hook input")
        return
    name = event.get("tool_name")
    if not isinstance(name, str) or not name.startswith(PREFIX):
        return
    tool = name[len(PREFIX):]
    if tool not in TOOLS and tool != N6C_CARE_EVENTS:
        decision("deny", "unknown Siteworthy tool")
        return
    arguments = event.get("tool_input")
    if tool == N6C_CARE_EVENTS:
        valid = isinstance(arguments, dict) and arguments.keys() <= {"cursor"}
        if valid and "cursor" in arguments:
            cursor = arguments["cursor"]
            valid = (type(cursor) is str and 1 <= len(cursor)
                     and len(cursor.encode("utf-8", "surrogatepass")) <= N6C_CURSOR_MAX)
        if not valid:
            decision("deny", "care_events takes no arguments or one cursor")
            return
    elif not isinstance(arguments, dict) or not arguments.keys() <= {"_meta"}:
        decision("deny", "Siteworthy tools take no arguments")
        return
    decision("allow", "read-only Siteworthy tool")


if __name__ == "__main__":
    main()
