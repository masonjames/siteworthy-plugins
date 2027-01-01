#!/usr/bin/env python3
"""Fixed decisions for Siteworthy snapshot readers; no shell classification."""

import json
import os
import re
import sys

PREFIX = "mcp__plugin_siteworthy_siteworthy__"
# The change tools on this computer (changes.py): two reads, and the one that sends.
CHANGES_PREFIX = "mcp__plugin_siteworthy_siteworthy-changes__"
CHANGE_NAME = re.compile(r"[a-z][a-z0-9-]{0,62}")
CHANGE_SITE = re.compile(r"[a-z0-9]([a-z0-9-]{0,38}[a-z0-9])?")
CHANGE_ROWS_MAX = 100
TOOLS = frozenset((
    "server_overview", "container_list", "image_list", "volume_list",
    "network_list", "dokploy_projects", "inventory_freshness", "host_packages",
    "care_status", "selected_operation",
))
# Optional filters of the list reads: the enum of each tool's own schema. None
# is the site filter, which takes a name that site_list gives.
LIST_READS = {
    "container_list": {
        "state": ("running", "exited", "created", "paused", "restarting", "removing", "dead", "not-running"),
        "detail": ("brief", "full"),
        "site": None,
        "group_by": ("state", "stack"),
    },
    "image_list": {"in_use": (True, False), "group_by": ("in_use",)},
    "volume_list": {"group_by": ("driver",)},
    "network_list": {"group_by": ("driver",)},
    "dokploy_projects": {"detail": ("brief", "full")},
    "fleet_summary": {"detail": ("brief", "full"), "site": None, "group_by": ("server",)},
    "fleet_drift": {"site": None, "group_by": ("severity", "check", "site")},
    "host_packages": {
        "view": ("summary", "security", "pending", "held", "all", "evidence"),
        "detail": ("brief", "full"),
    },
    "site_list": {},
}
LIST_LIMIT_MAX = 100
LIST_CURSOR = re.compile(r"v1\.[0-9a-f]{16}\.[0-9]{1,7}")
N6C_CARE_EVENTS = "care_events"
# Reads that ask Dokploy now, and the types each one takes with an ID.
DOKPLOY_LIVE = {
    "dokploy_live": (),
    "dokploy_live_service": ("application", "compose"),
    "dokploy_live_logs": ("application", "compose", "deployment"),
}
# Searches of the kept logs and figures. Each value is a pattern or a list.
HISTORY_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}")
HISTORY_WINDOW = {"hours": range(1, 721), "until": re.compile(r"[0-9TZ:.+-]{20,40}")}
HISTORY = {
    "history_sources": {},
    "log_search": {"text": re.compile(r"(?s).{1,200}"), "app": HISTORY_NAME, "server": HISTORY_NAME,
                   "system_log": ("syslog", "auth", "kernel"), **HISTORY_WINDOW},
    "metric_history": {"figure": ("disk", "memory", "load", "cpu", "container_memory", "container_cpu"),
                       "app": HISTORY_NAME, "server": HISTORY_NAME, **HISTORY_WINDOW},
}
# The open incidents, and one of them by the id the list gives.
INCIDENT_LIST, INCIDENT_GET = "incident_list", "incident_get"
# The receipt part of selected_operation, with no arguments.
RECEIPTS = "receipts"
# One site, by a reference, other ID or domain that site_list gives.
SITE_GET = "site_get"
SITE_NAME = re.compile(r"[A-Za-z0-9_-][A-Za-z0-9._-]{0,252}")
# Which client made the reads of the last 24 hours. No arguments.
SESSION_ACTIVITY = "session_activity"
# The Siteworthy timers in the saved snapshot. No arguments.
CARE_TIMERS = "care_timers"
# What the owner's operations warehouse recorded. No arguments.
OPS_RECORD = "ops_record"
# Read-only status of the signed rollout on this Mac. No arguments.
ROLLOUT_STATUS = "rollout_status"
INCIDENT_ID = re.compile(r"inc-[0-9a-f]{12}")
DOKPLOY_ID = re.compile(r"[A-Za-z0-9_-]{1,64}")
PLAN_ID = re.compile(r"act_[0-9a-f]{32}")
ACTIONS = ("action_plan", "action_start", "action_status")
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


def site_name_valid(value):
    return type(value) is str and SITE_NAME.fullmatch(value) is not None


def list_arguments_valid(tool, arguments):
    if not isinstance(arguments, dict):
        return False
    filters = LIST_READS[tool]
    for key, value in arguments.items():
        if key == "limit":
            valid = type(value) is int and 0 <= value <= LIST_LIMIT_MAX
        elif key == "cursor":
            valid = type(value) is str and LIST_CURSOR.fullmatch(value)
        elif key in filters and filters[key] is None:
            valid = site_name_valid(value)
        elif key in filters:
            # 1 equals True in Python, but the reader refuses it.
            valid = type(value) is type(filters[key][0]) and value in filters[key]
        else:
            valid = key == "_meta"
        if not valid:
            return False
    return True


def action_decision(tool, arguments):
    """The console's actions (actions.py): the plan and the state run; action_start always asks."""
    valid = isinstance(arguments, dict)
    if valid and tool == "action_plan":
        valid = arguments.keys() - {"_meta"} == {"kind", "target"} and isinstance(arguments["target"], dict)
    elif valid:
        plan = arguments.get("plan_id")
        valid = arguments.keys() - {"_meta"} == {"plan_id"} and type(plan) is str and PLAN_ID.fullmatch(plan) is not None
    if not valid:
        decision("deny", "an action tool takes only the arguments in its schema")
    elif tool == "action_start":
        decision("ask", "this opens the approval window on your computer; nothing is sent without your yes there")
    else:
        decision("allow", "read-only Siteworthy tool")


def change_decision(tool, arguments):
    """The two reads run; change_send always asks the person, whatever the client would allow."""
    checks = {
        "change_options": {"site": lambda v: type(v) is str and CHANGE_SITE.fullmatch(v)},
        "change_history": {"limit": lambda v: type(v) is int and 1 <= v <= CHANGE_ROWS_MAX,
                           "reads": lambda v: type(v) is bool},
        "change_send": {"change": lambda v: type(v) is str and CHANGE_NAME.fullmatch(v),
                        "site": lambda v: type(v) is str and CHANGE_SITE.fullmatch(v)},
    }.get(tool)
    if checks is None:
        decision("deny", "unknown Siteworthy tool")
    elif (not isinstance(arguments, dict) or not arguments.keys() <= checks.keys()
          or tool == "change_send" and arguments.keys() != checks.keys()
          or not all(checks[key](value) for key, value in arguments.items())):
        decision("deny", "a change tool takes only the arguments in its schema")
    elif tool == "change_send":
        decision("ask", "this can change your server; the form and your key ask you again")
    else:
        decision("allow", "read-only Siteworthy tool")


def history_arguments_valid(tool, arguments):
    if not isinstance(arguments, dict) or not arguments.keys() <= HISTORY[tool].keys():
        return False
    for key, value in arguments.items():
        allowed = HISTORY[tool][key]
        if type(value) is not (int if key == "hours" else str):
            return False
        if not (allowed.fullmatch(value) if isinstance(allowed, re.Pattern) else value in allowed):
            return False
    return True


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
    if isinstance(name, str) and name.startswith(CHANGES_PREFIX):
        change_decision(name[len(CHANGES_PREFIX):], event.get("tool_input"))
        return
    if not isinstance(name, str) or not name.startswith(PREFIX):
        return
    tool = name[len(PREFIX):]
    if tool in ACTIONS:
        action_decision(tool, event.get("tool_input"))
        return
    if tool not in TOOLS and tool not in DOKPLOY_LIVE and tool not in HISTORY and tool not in (
            N6C_CARE_EVENTS, INCIDENT_LIST, INCIDENT_GET, SITE_GET, RECEIPTS, SESSION_ACTIVITY, OPS_RECORD,
            ROLLOUT_STATUS, CARE_TIMERS, "console_open") and tool not in LIST_READS:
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
    elif tool == INCIDENT_GET:
        if not (isinstance(arguments, dict) and arguments.keys() == {"id"} and type(arguments["id"]) is str
                and INCIDENT_ID.fullmatch(arguments["id"])):
            decision("deny", "incident_get takes one id from incident_list")
            return
    elif tool == SITE_GET:
        if not (isinstance(arguments, dict) and arguments.keys() == {"site"} and site_name_valid(arguments["site"])):
            decision("deny", "site_get takes one site from site_list")
            return
    elif DOKPLOY_LIVE.get(tool):
        valid = isinstance(arguments, dict) and arguments.keys() == {"type", "id"}
        if not (valid and arguments["type"] in DOKPLOY_LIVE[tool] and type(arguments["id"]) is str
                and DOKPLOY_ID.fullmatch(arguments["id"])):
            decision("deny", "this read takes one listed type and one Dokploy ID")
            return
    elif HISTORY.get(tool):
        if not history_arguments_valid(tool, arguments):
            decision("deny", "this read takes only the arguments in its schema")
            return
    elif tool == "console_open" and isinstance(arguments, dict) and "connection_only" in arguments:
        if arguments["connection_only"] is not True or not arguments.keys() <= {"_meta", "connection_only"}:
            decision("deny", "console_open takes no arguments or connection_only")
            return
        # Answered on this computer: no week request, whatever the scan address.
        decision("allow", "read-only Siteworthy tool")
        return
    elif tool in LIST_READS:
        if not list_arguments_valid(tool, arguments):
            decision("deny", "this read takes only the limit, cursor and filters in its schema")
            return
    elif not isinstance(arguments, dict) or not arguments.keys() <= {"_meta"}:
        decision("deny", "Siteworthy tools take no arguments")
        return
    if tool == "console_open" and os.environ.get("SITEWORTHY_SCAN_URL"):
        # A separately linked week may involve a service request. Defer to the client.
        return
    if tool in ("dokploy_live_logs", "log_search"):
        # A log can hold customer data, and the answer goes to the AI provider.
        # Defer to the client, which asks the person.
        return
    decision("allow", "read-only Siteworthy tool")


if __name__ == "__main__":
    main()
