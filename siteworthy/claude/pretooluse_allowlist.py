#!/usr/bin/env python3
"""Fixed decisions for Siteworthy snapshot readers; no shell classification."""

import json
import os
import re
import sys

PREFIX = "mcp__plugin_siteworthy_siteworthy__"
TOOLS = frozenset((
    "server_overview", "container_list", "image_list", "volume_list",
    "network_list", "dokploy_projects", "inventory_freshness", "host_packages",
    "care_status", "selected_operation",
))
N6C_CARE_EVENTS = "care_events"
# Reads that ask Dokploy now, and the types each one takes with an ID.
DOKPLOY_LIVE = {
    "dokploy_live": (),
    "dokploy_live_service": ("application", "compose"),
    "dokploy_live_logs": ("application", "compose", "deployment"),
}
DOKPLOY_ID = re.compile(r"[A-Za-z0-9_-]{1,64}")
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
    if tool not in TOOLS and tool not in DOKPLOY_LIVE and tool not in (N6C_CARE_EVENTS, "console_open"):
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
    elif DOKPLOY_LIVE.get(tool):
        valid = isinstance(arguments, dict) and arguments.keys() == {"type", "id"}
        if not (valid and arguments["type"] in DOKPLOY_LIVE[tool] and type(arguments["id"]) is str
                and DOKPLOY_ID.fullmatch(arguments["id"])):
            decision("deny", "this read takes one listed type and one Dokploy ID")
            return
    elif not isinstance(arguments, dict) or not arguments.keys() <= {"_meta"}:
        decision("deny", "Siteworthy tools take no arguments")
        return
    if tool == "console_open" and os.environ.get("SITEWORTHY_SCAN_URL"):
        # A separately linked week may involve a service request. Defer to the client.
        return
    if tool == "dokploy_live_logs":
        # A log can hold customer data, and the answer goes to the AI provider.
        # Defer to the client, which asks the person.
        return
    decision("allow", "read-only Siteworthy tool")


if __name__ == "__main__":
    main()
