"""The siteworthy server as an MCP Apps host sees it: the read-only reader over SSH, plus the console.

A client that draws MCP apps (ChatGPT desktop) needs one tool that opens the console and one
resource that is the console's page. The reader on the server has neither. This proxy starts
the same reader the Claude plugin uses, pins that local selection across retries,
and answers what the reader cannot: it adds `console_open`
to the tool list, answers that tool, and serves the page. It makes no read of its own and
adds no write.

With no connection set up at all (a person with no server yet), there is no reader to start. The
proxy then answers alone: the console tool, the page, and a plain "not connected" to every read,
and the console shows its labelled samples (issue #970). The same holds if connect.sh did not confirm
access and the reader exits 255 before the deadline at start (issue #969). That one
handshake, made only while the record exists, is the proxy's only exchange of its own. It never shows
the samples otherwise.

When the reader exits 255 before sending any byte (for example while Tailscale is waking up),
the proxy retries with a short backoff and, if still unreachable, stays up to answer cleanly
instead of exiting 255.
"""
import concurrent.futures
import importlib.util
import json
import os
import re
import selectors
import signal
import subprocess
import sys
import threading
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# The launcher's own rules (its version, the release note) come from summary.py, the
# reader it starts; loading it writes no bytecode into the installed plugin.
sys.dont_write_bytecode = True
_SPEC = importlib.util.spec_from_file_location("siteworthy_summary", os.path.join(ROOT, "claude", "summary.py"))
summary = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(summary)
URI = "ui://siteworthy/console"
MIME = "text/html;profile=mcp-app"
OPEN = "console_open"
FLEET = "fleet_overview"
FLEET_SCOPES = ("current", "all")
OWNER_ONLY_NOTICE = "Owner-only local lens across connected read-only snapshots. Does not create tenant isolation."
ICON = ("data:image/svg+xml,%3Csvg%20xmlns%3D%22http%3A//www.w3.org/2000/svg%22%20viewBox%3D%220%200%201024%201024%22%20"
        "width%3D%221024%22%20height%3D%221024%22%3E%3Crect%20width%3D%221024%22%20height%3D%221024%22%20fill%3D%22%2312263f%22/%3E"
        "%3Crect%20y%3D%22512%22%20width%3D%221024%22%20height%3D%22512%22%20fill%3D%22%23c5432b%22/%3E%3Ccircle%20cx%3D%22512%22%20"
        "cy%3D%22512%22%20r%3D%22218%22%20fill%3D%22none%22%20stroke%3D%22%23f6f4ee%22%20stroke-width%3D%2264%22/%3E%3Crect%20"
        "x%3D%22150%22%20y%3D%22480%22%20width%3D%22724%22%20height%3D%2264%22%20rx%3D%224%22%20fill%3D%22%23f6f4ee%22/%3E%3C/svg%3E")
NOAUTH = [{"type": "noauth"}]
TOOL = {
    "name": OPEN,
    "title": "Siteworthy",
    "description": "Open the Siteworthy console: this server's care, restore tests, updates and receipts as cards. "
                   "Read-only. The console makes the reads itself.",
    "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    "annotations": {"readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": False},
    "icons": [{"src": ICON}],
    "_meta": {
        "ui": {"resourceUri": URI},
        "openai/ui": {"entrypoints": [{"type": "global"}, {"type": "thread"}]},
        "com.google.antigravity/ui": {
            "entrypoints": [
                {"type": "aux_pane", "title": "Siteworthy"},
                {"type": "global", "title": "Siteworthy"},
            ]
        },
        "securitySchemes": NOAUTH,
    },
}
FLEET_TOOL = {
    "name": FLEET,
    "title": "Fleet Overview",
    "description": "Read-only owner-only local lens across connected Siteworthy snapshots "
                   "(scope: current or all, or one local profile). Does not create tenant isolation.",
    "inputSchema": {
        "type": "object",
        "properties": {
            "scope": {"type": "string", "enum": list(FLEET_SCOPES)},
            "profile": {"type": "string", "pattern": "^[a-z0-9][a-z0-9-]{0,62}$"},
        },
        "additionalProperties": False,
    },
    "annotations": {"readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": False},
    "_meta": {"securitySchemes": NOAUTH},
}
RESOURCE = {
    "uri": URI, "name": "console", "title": "Siteworthy console", "mimeType": MIME,
    "_meta": {"openai/ui": {"availableDisplayModes": ["inline", "fullscreen"], "preferredDisplayMode": "fullscreen"},
              "ui": {"prefersBorder": False}},
}
OPENED = {
    "content": [{"type": "text", "text": "The Siteworthy console is open. It reads the server itself and changes nothing."}],
    "structuredContent": {"opened": True},
    "isError": False,
}
# Said only when this computer has no connection set up: the console then shows its samples.
UNCONNECTED = {
    "content": [{"type": "text", "text": "The Siteworthy console is open. This computer is not connected to a server yet, so "
                                         "Care, Changes and Receipts show labelled samples for a made-up site. Nothing is read or changed."}],
    "structuredContent": {"opened": True, "connection": "none"},
    "isError": False,
}
NOT_READ = {
    "content": [{"type": "text", "text": "Siteworthy is not connected to a server yet, so there is nothing to read."}],
    "isError": True,
}
INSTRUCTIONS = ("Siteworthy is not connected to a server yet. The console (console_open) shows labelled samples of "
                "Care, Changes and Receipts for a made-up site; they are not about the person's site or server.")
# Two failed checks cannot distinguish a missing grant from a network or host key failure.
WAITING = {
    "content": [{"type": "text", "text": "The Siteworthy console is open. Siteworthy could not confirm access. "
                                         "Care, Changes and Receipts show labelled samples for a made-up site. "
                                         "Nothing is read or changed."}],
    "structuredContent": {"opened": True, "connection": "waiting"},
    "isError": False,
}
NOT_YET = {
    "content": [{"type": "text", "text": "Siteworthy could not confirm access. No server data is available. "
                                         "Check with the server owner before trying again."}],
    "isError": True,
}
WAITING_INSTRUCTIONS = ("Siteworthy could not confirm access. Check with the server owner before trying again. "
                        "Never ask for keys or an invitation in chat. The console (console_open) shows labelled "
                        "samples of Care, Changes and Receipts for a made-up site.")
UNREACHABLE = "Siteworthy could not connect to the server. Check the connection and access with the server owner."
CHANGED = "The Siteworthy connection changed. Restart your client and open a new chat before reading again."
INVALID = "Siteworthy cannot verify the local connection. Check the selected profile and file permissions, then restart the client."
INVALID_RESULT = {"content": [{"type": "text", "text": INVALID}],
                  "structuredContent": {"connection": "invalid"}, "isError": True}
# A refused profile is a hard stop. Only an absent connection or unconfirmed access offers samples.
ALONE = {"none": (UNCONNECTED, NOT_READ, INSTRUCTIONS),
         "waiting": (WAITING, NOT_YET, WAITING_INSTRUCTIONS),
         "invalid": (INVALID_RESULT, INVALID_RESULT, INVALID)}
SESSION = "siteworthy/session"
CONNECTION = "siteworthy/connection"
CONNECTIONS_META = "siteworthy/connections"
SCOPES_META = "siteworthy/scopes"
RESERVED_META = (CONNECTION, SESSION, CONNECTIONS_META, SCOPES_META)
KNOWN_TOOLS = frozenset(summary.CHECK_TOOLS) | {OPEN, FLEET, "fleet_summary", "fleet_drift"}
# Delays (seconds) before each retry when the reader exits 255 before sending any byte.
RETRY_BACKOFF = (0.5, 1.5)
FLEET_OVERALL_TIMEOUT = 5.0
FLEET_MAX_TARGETS = 8
FLEET_MAX_BYTES = 2 * 1024 * 1024
FLEET_TOOLS = ("inventory_freshness", "server_overview", "container_list", "care_status")
FLEET_REQUESTS = b"".join(json.dumps(message, separators=(",", ":")).encode() + b"\n" for message in (
    {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
        "protocolVersion": summary.PROTOCOL, "capabilities": {},
        "clientInfo": {"name": "siteworthy-fleet", "version": "1"}}},
    {"jsonrpc": "2.0", "method": "notifications/initialized"},
    {"jsonrpc": "2.0", "id": 2, "method": "tools/call",
     "params": {"name": "inventory_freshness", "arguments": {}}},
    {"jsonrpc": "2.0", "id": 3, "method": "tools/call",
     "params": {"name": "server_overview", "arguments": {}}},
    {"jsonrpc": "2.0", "id": 4, "method": "tools/call",
     "params": {"name": "container_list", "arguments": {}}},
    {"jsonrpc": "2.0", "id": 5, "method": "tools/call",
     "params": {"name": "care_status", "arguments": {}}},
))
WORDPRESS_PATTERN = re.compile(r"wordpress|(?:^|[-_./:])wp(?:[-_./:]|$)")


class ConnectionPin:
    """One validated local selection per proxy. Never follow a switch mid-session."""

    def __init__(self, values):
        self.name = values.get("name")
        self.invite = values.get("invite")
        self.argv = summary.ssh_argv(values)
        self.session = os.urandom(16).hex()
        self.invalid = threading.Event()

    def changed(self):
        # Compare the name AND the complete command, including selectors even
        # when the alias is unchanged. Local voice preferences do not affect it.
        if not self.invalid.is_set():
            try:
                current = summary.connection(expected=self.name)
                if (current.get("name") != self.name or current.get("invite") != self.invite
                        or summary.ssh_argv(current) != self.argv):
                    self.invalid.set()
            except (OSError, summary.Refused, ValueError):
                self.invalid.set()
        return self.invalid.is_set()

    def opened(self, result):
        # App-only metadata. Never add connection names to content, the model's
        # structured result, an error, the reader's arguments or instructions.
        meta = {SESSION: self.session}
        if self.name:
            meta[CONNECTION] = self.name
            connections = summary.list_connections(current=self.name)
            if connections:
                meta[CONNECTIONS_META] = connections
                meta[SCOPES_META] = [
                    {"id": "profile:" + conn["name"], "label": conn["label"], "profile": conn["name"]}
                    for conn in connections
                ] + [{"id": "all", "label": "All Clients (God View)"}]
        return dict(result, _meta=meta)


def strip_pin(obj):
    """Reserve proxy metadata fields in either direction."""
    meta = obj.get("_meta") if isinstance(obj, dict) else None
    if isinstance(meta, dict) and any(key in meta for key in RESERVED_META):
        for key in RESERVED_META:
            meta.pop(key, None)
        return True
    return False


def changed_result():
    return {"content": [{"type": "text", "text": CHANGED}],
            "structuredContent": {"connection": "changed"}, "isError": True}


def page():
    with open(os.path.join(ROOT, "app", "console.html"), encoding="utf-8") as handle:
        return handle.read()


def console_tool():
    if not os.environ.get("SITEWORTHY_SCAN_URL"):
        return TOOL
    return dict(TOOL, annotations=dict(TOOL["annotations"], openWorldHint=True),
                description=TOOL["description"] + " Also checks the configured service for a separately linked week.")


def console_result(base):
    # A default endpoint for explicit scans does not opt the console into week reads.
    if not os.environ.get("SITEWORTHY_SCAN_URL"):
        return base
    week = summary.week_module().public_week(summary.week_files)
    if week is None:
        return base
    text = base["content"][0]["text"].removesuffix(" Nothing is read or changed.")
    return dict(base, content=[{"type": "text", "text": text + " A separate check for your linked week was attempted."}],
                structuredContent=dict(base["structuredContent"], week=week))


def local(message, read_page=page):
    """The reply this proxy gives itself, or None when the message is the reader's to answer."""
    if not isinstance(message, dict) or "id" not in message:
        return None
    method, params = message.get("method"), message.get("params")
    params = params if isinstance(params, dict) else {}
    if method == "tools/call" and params.get("name") == OPEN:
        return {"result": console_result(OPENED)}
    if method == "resources/list":
        return {"result": {"resources": [RESOURCE]}}
    if method == "resources/templates/list":
        return {"result": {"resourceTemplates": []}}
    if method == "resources/read":
        if params.get("uri") != URI:
            return {"error": {"code": -32002, "message": "Resource not found"}}
        try:
            text = read_page()
        except OSError:
            return {"error": {"code": -32603, "message": "The console page is missing from this plugin"}}
        return {"result": {"contents": [{"uri": URI, "mimeType": MIME, "text": text, "_meta": RESOURCE["_meta"]}]}}
    return None


def unconnected(home=None):
    """Whether this computer has no Siteworthy connection set up at all: neither the
    `connection` file nor the `connections` folder exists. Only their absence is looked at,
    never their contents. Anything else, including a path that cannot be looked at, is a
    connection, and the reader starts as before."""
    home = os.environ.get("HOME", "") if home is None else home
    if not os.path.isabs(home):
        return False
    for part in ("connection", "connections"):
        try:
            os.lstat(os.path.join(home, ".config", "siteworthy", part))
        except FileNotFoundError:
            continue
        except (OSError, ValueError):
            return False
        return False
    return True


def alone(message, read_page=page, connection="none"):
    """The reply to a message when there is no reader: a request is answered here, a
    notification or a line that is not a request gets none (None). `connection` says why
    there is no reader: "none", "waiting" or "invalid"."""
    if not isinstance(message, dict) or "id" not in message or not isinstance(message.get("method"), str):
        return None
    opened, not_read, instructions = ALONE[connection]
    method, params = message["method"], message.get("params")
    params = params if isinstance(params, dict) else {}
    if method == "tools/call":
        return {"result": console_result(opened) if params.get("name") == OPEN and connection != "invalid" else not_read}
    reply = local(message, read_page)
    if reply is not None:
        return reply
    if method == "initialize":
        version = params.get("protocolVersion")
        return {"result": {"protocolVersion": version if isinstance(version, str) and len(version) <= 32 else "2025-06-18",
                           "capabilities": {"tools": {}, "resources": {}},
                           "serverInfo": {"name": "siteworthy", "version": summary.plugin_version() or "unknown"},
                           "instructions": instructions}}
    if method == "tools/list":
        return {"result": {"tools": [dict(TOOL, description=INVALID) if connection == "invalid" else console_tool()]}}
    if method == "ping":
        return {"result": {}}
    return {"error": {"code": -32601, "message": "Method not found"}}


def serve_alone(source, sink, read_page=page, connection="none"):
    """Answer every request with no reader, until `source` ends. Returns the exit status."""
    for line in source:
        message = parse(line)
        reply = alone(message, read_page, connection)
        if reply is not None:
            sink.write((json.dumps({"jsonrpc": "2.0", "id": message["id"], **reply}, separators=(",", ":"), ensure_ascii=False) + "\n").encode("utf-8", "replace"))
            sink.flush()
    return 0


def unreachable_tools(reason=UNREACHABLE):
    """The read-only tool surface advertised when the server cannot be reached."""
    tools = []
    for name in summary.CHECK_TOOLS:
        schema = (
            {"type": "object", "properties": {"cursor": {"type": "string", "maxLength": 4096}}, "additionalProperties": False}
            if name == "care_events"
            else {"type": "object", "properties": {}, "additionalProperties": False}
        )
        tools.append({
            "name": name,
            "description": reason,
            "inputSchema": schema,
            "annotations": {"readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": False},
            "_meta": {"securitySchemes": NOAUTH},
        })
    tools.append(dict(FLEET_TOOL, description=reason))
    tools.append(console_tool())
    return tools


CONNECTION_ERRORS = {
    "timeout": "The server connection timed out. Check your network and VPN before trying again.",
    "host-key-or-auth-refused": "SSH refused the host identity or sign-in. Ask the server owner to verify access. Keep the existing host key.",
    "network-unreachable": "The network route is unavailable. Check your network and Tailscale connection.",
    "config-invalid": "SSH could not use its configuration. Ask the server owner to check your setup.",
    "unknown": UNREACHABLE,
}


def connection_error(raw):
    """Only classify fixed SSH diagnostics. Never surface hostnames or stderr."""
    text = raw.lower()
    for reason, fragments in (
            ("host-key-or-auth-refused", (b"host key verification failed", b"remote host identification has changed",
                                          b"permission denied (", b"strict checking")),
            ("config-invalid", (b"bad configuration option", b"bad owner or permissions", b"bad stdio forwarding")),
            ("timeout", (b"timed out", b"connection timeout")),
            ("network-unreachable", (b"no route to host", b"network is unreachable", b"could not resolve hostname"))):
        if any(v in text for v in fragments):
            return reason
    return "unknown"


def unreachable_reply(message, read_page=page, changed=False, failure="unknown"):
    """The JSON-RPC reply when the SSH reader stayed unreachable across all retries, or None for notifications."""
    if not isinstance(message, dict) or "id" not in message:
        return None
    method = message.get("method")
    reason = CHANGED if changed else CONNECTION_ERRORS[failure]
    if method == "initialize":
        body = {
            "result": {
                "protocolVersion": summary.PROTOCOL,
                "capabilities": {"tools": {}, "resources": {}},
                "serverInfo": {"name": "siteworthy", "version": summary.plugin_version() or "0.0.0"},
                "instructions": reason,
            }
        }
    elif method == "ping":
        body = {"result": {}}
    elif method == "tools/list":
        body = {"result": {"tools": unreachable_tools(reason)}}
    elif method == "tools/call":
        params = message.get("params")
        name = params.get("name") if isinstance(params, dict) else None
        if name not in KNOWN_TOOLS:
            body = {"error": {"code": -32602, "message": "Invalid params"}}
        elif changed:
            body = {"result": changed_result()}
        else:
            body = {"result": {"content": [{"type": "text", "text": reason}], "isError": True,
                           "structuredContent": {"connectionError": failure}}}
    else:
        body = local(message, read_page) or {"error": {"code": -32601, "message": "Method not found"}}
    return {"jsonrpc": "2.0", "id": message["id"], **body}


def update_command():
    return {"antigravity": summary.ANTIGRAVITY_UPDATE, "claude": summary.CLAUDE_UPDATE,
            "gemini": summary.GEMINI_UPDATE}.get(os.environ.get("SITEWORTHY_CLIENT"), summary.CODEX_UPDATE)


# These sections use a fixed, singular notice for reference prose. Never walk
# arbitrary nested objects: each exposure finding's licence notices, care
# limits, operator evidence and the metadata of later readers must survive.
OVERVIEW_REFERENCES = (
    "apt_authentication_evidence", "apt_policy_evidence", "exposure", "host_figures",
    "kernel_boot_artifacts", "package_exceptions", "package_summary", "package_transactions",
    "reboot_evidence", "service_libc", "sites", "snap_evidence", "support_window",
    "tailscale_evidence", "updater_execution", "updater_policy", "webroot_check",
)


# The budget is on one physical reply, after pinning and any update note.
OVERVIEW_LIMIT = 12 * 1024


def frame(message):
    return (json.dumps(message, separators=(",", ":"), ensure_ascii=False) + "\n").encode("utf-8", "replace")


def request_brief(message):
    """Presentation only. Send no new arguments, reads, or connection data."""
    if not isinstance(message, dict) or "id" not in message or message.get("method") != "tools/call":
        return False
    params = message.get("params")
    if not isinstance(params, dict) or params.get("name") != "server_overview" or params.get("arguments", {}) != {}:
        return False
    meta = params.setdefault("_meta", {})
    if not isinstance(meta, dict):
        return False
    meta["siteworthy/overview"] = "brief-v1"
    return True


def overview_text(data):
    text = json.dumps(data, separators=(",", ":"), ensure_ascii=False)
    return text.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")


def limited_overview(message):
    """Keep the reader's failure and add whole groups in priority order.
    The reader cannot know the final ID, session or local upgrade note."""
    result = message["result"]
    data = result["structuredContent"]
    block = result["content"][-1]
    result["isError"] = True
    warning = "Incomplete overview. Urgent warnings may not fit. Ask the operator for the full overview."
    limited = {"overview_detail": "size-limit", "message": warning}
    result["structuredContent"] = limited
    if data.get("overview_detail") == "size-limit" and isinstance(data.get("message"), str):
        # Preserve the reader's own bounded error, never an ordinary success message.
        limited["message"] = data["message"]
        block["text"] = overview_text(limited)
        if not data["message"].strip() or len(frame(message)) > OVERVIEW_LIMIT:
            limited["message"] = warning
    elif "message" in data:
        data.setdefault("reader_message", data["message"])
    # Never split an advisory from its licences. Keep exposed and served
    # counts when the actual findings or paths cannot fit.
    for key, detail in (("webroot_check", ("served", "unknown", "untrusted_origin")), ("exposure", ("sites",))):
        if isinstance(data.get(key), dict):
            data[key] = {k: v for k, v in data[key].items() if k not in detail}
    for group in (
        ("reader_message",), ("notice", "observed_at", "reader_clock_status"),
        ("server_label", "site_label", "boundary"), ("reboot_status", "reboot_status_reason"),
        ("webroot_check",), ("exposure",), ("care_status",),
        ("package_counts_valid", "pending_security_packages_known", "package_summary"),
        ("failures", "failures_omitted"), ("care_attention",), ("host",),
        ("advisory",), ("maintenance_case",), ("plugin_update", "plugin_update_approval"),
        ("security_offers",), ("receipt_log", "maintenance", "local_recovery", "supplied_signed_recovery"),
        ("reader_version", "reader_version_known", "runtime_observation_stale"),
        ("dokploy_projects_known", "dokploy_view", "dokploy_coverage", "counts"), ("sites",),
    ):
        additions = {k: data[k] for k in group if k in data}
        if not additions:
            continue
        limited.update(additions)
        block["text"] = overview_text(limited)
        if len(frame(message)) > OVERVIEW_LIMIT:
            for key in additions:
                del limited[key]
    block["text"] = overview_text(limited)


def bound_overview(message):
    """Older readers ignore the presentation hint. Keep the existing host
    response unless both copies together exceed the client budget. Do not
    guess the validity of counts, the reboot status or any missing field."""
    if len(frame(message)) <= OVERVIEW_LIMIT:
        return
    result = message["result"]
    data = result["structuredContent"]
    if result.get("isError") or data.get("overview_detail") == "size-limit":
        return limited_overview(message)
    block = result["content"][-1]  # A one-time update note may now precede it.
    for key in ("docker_component_versions", "docker_package_comparison", "kernel_boot_artifacts", "updater_runtime"):
        data.pop(key, None)
    for key in ("apt_authentication_evidence", "apt_policy_evidence", "package_exceptions",
                "package_transactions", "snap_evidence"):
        section = data.get(key)
        if not isinstance(section, dict):
            continue
        if (any(value for name, value in section.items() if "omitted" in name or "failure" in name)
                or section.get("status") == "partial" or section.get("latest_outcome", "unknown") != "unknown"):
            # Retain warnings without carrying the legacy package tables.
            data[key] = {name: value for name, value in section.items()
                         if "failure" in name or "omitted" in name
                         or name in ("known", "status", "latest_outcome", "snapshot_stale", "package_metadata_stale")}
            continue
        del data[key]
    data["overview_detail"] = ("Limited saved overview. Ask for host_packages only for explicit package "
                               "or runtime detail. Missing evidence is unknown.")
    block["text"] = overview_text(data)
    if len(frame(message)) <= OVERVIEW_LIMIT:
        return
    for key, fields in (
        ("updater_policy", ("periodic_declarations", "untrusted_allowed_origins", "untrusted_origins_pattern")),
        ("care_source", ("references",)),
        ("care_expectations", ("source", "next_action")),
        ("plugin_update", ("candidate_artifact_digest", "recovery_evidence_digest")),
        ("plugin_update_approval", ("risk", "notice")),
    ):
        section = data.get(key)
        if isinstance(section, dict):
            for field in fields:
                section.pop(field, None)
    # Keep service outcomes. Invocation IDs and timer internals are
    # available in host_packages on an explicit detail request.
    execution = data.get("updater_execution")
    if isinstance(execution, dict) and isinstance(execution.get("units"), list):
        for unit in execution["units"]:
            if isinstance(unit, dict):
                unit.pop("timer", None)
                unit.pop("invocation_id", None)
    # Retain the comparison result, provenance and stale flag. Never
    # normalize an unknown service image into the console's refusal shape.
    for key, fields in (("service_image", ("disk_sha256", "running_sha256")), ("support_window", ("source_sha256",))):
        section = data.get(key)
        if isinstance(section, dict) and section.get("known") is True:
            for field in fields:
                section.pop(field, None)
    data["overview_detail"] = "See care_status, selected_operation. Package and timer detail via host_packages on request."
    block["text"] = overview_text(data)
    if len(frame(message)) <= OVERVIEW_LIMIT:
        return
    limited_overview(message)


def compact_overview(result):
    """Trim fixed explanatory prose in both copies of one host overview.

    Keep all observations, including unknowns, omitted counts, untrusted fields
    and failures. Older readers still supply the raw evidence without verdicts.
    Never guess a result's tool from its shape or collapse other text blocks.
    """
    if not isinstance(result, dict):
        return
    data, content = result.get("structuredContent"), result.get("content")
    if (not isinstance(data, dict) or "evidence_scope" in data
            or not isinstance(data.get("notice"), str) or not isinstance(content, list) or len(content) != 1):
        return
    block = content[0]
    if (not isinstance(block, dict) or block.get("type") != "text" or not isinstance(block.get("text"), str)
            or parse(block["text"]) != data):
        return
    # A reader size-limit error can lack a host (inventory unavailable).
    # Keep other failed or noncanonical replies untouched.
    if result.get("isError", False) is not False:
        return result.get("isError") is True and data.get("overview_detail") == "size-limit"
    if not isinstance(data.get("host"), dict):
        return
    if "overview_detail" in data:
        return True
    for key in OVERVIEW_REFERENCES:
        section = data.get(key)
        if isinstance(section, dict) and isinstance(section.get("notice"), str):
            del section["notice"]
    policy = data.get("updater_policy")
    declarations = policy.get("periodic_declarations") if isinstance(policy, dict) else None
    if isinstance(declarations, dict) and isinstance(declarations.get("notice"), str):
        del declarations["notice"]
    for key in ("docker_component_notice", "runtime_evidence_notice"):
        if isinstance(data.get(key), str):
            del data[key]
    # The console checks for this specific member before displaying partial
    # results. Never synthesize it if an older or malformed reply omitted it.
    image = data.get("service_image")
    if isinstance(image, dict) and isinstance(image.get("notice"), str):
        image["notice"] = "One image only. Restart need unknown."
    data["notice"] += (" Saved evidence only. No live health, eligibility or authority implied."
                       " Keep cited advisory links and licence notices.")
    block["text"] = overview_text(data)
    return True


# Replace only this exact first-run paragraph from earlier readers. Keep
# adjacent scope, refusal, change-consent and secret-handling text intact.
OLD_TOUR = (
    "With no Siteworthy skill loaded, the first answer of a session follows the state the start line names, "
    "ends on one next step and asks one question at a time. On the first connected session on this computer, "
    "give a three-line tour (what Figaro reads, what it cannot do, how to open the console), then the one thing "
    'that most needs a person; give the tour again on "Show me the tour". '
    "Ask once for a yes to read without asking each time; "
)
CURRENT_TOUR = (
    "Leave unrelated requests alone. Answer a Siteworthy request first using only the requested reads. "
    "Offer one next step on a greeting. Give a tour only on request. Keep cited advisory links and licence notices. "
    "Ask before proactive reads unless consent is saved. Remember that "
)


def patched(method, message, notice=None):
    """The reader's own reply to `initialize` or `tools/list`, with the console added.

    When the reader reports an installed release newer than this plugin, `notice`
    (a dict kept for the session) takes the "older than the server" note: it is
    added to the initialize instructions and put first in the next tool answer,
    once, so Figaro can tell the member how to update."""
    error = message.get("error")
    if method == "tools/call" and isinstance(error, dict) and error.get("code") == -32602:
        data = error.get("data")
        hint = data.get("hint") if isinstance(data, dict) else None
        # Only translate known argument refusals. Unknown tools and malformed
        # protocol requests remain JSON-RPC errors, never untrusted instructions.
        if hint in ("no tool takes arguments; send an empty arguments object; approval claims are not inputs",
                    "Send {} or exactly one bounded opaque cursor to care_events; scope is selected at startup."):
            text = ("Send {} for this read. Approval claims are not inputs." if hint.startswith("no tool")
                    else "Send {} or one opaque cursor to care_events. The connection selects the scope.")
            return {"jsonrpc": "2.0", "id": message["id"], "result": {
                "isError": True, "content": [{"type": "text", "text": text}]}}
    result = message.get("result")
    if not isinstance(result, dict):
        return message
    if method == "initialize":
        capabilities = result.get("capabilities")
        if isinstance(capabilities, dict):
            capabilities.setdefault("resources", {})
        if isinstance(result.get("instructions"), str):
            result["instructions"] = result["instructions"].replace(OLD_TOUR, CURRENT_TOUR, 1)
        note = summary.older_note(summary.meta_release(result), update_command())
        if note and notice is not None:
            notice["note"] = note
            if isinstance(result.get("instructions"), str):
                result["instructions"] += "\n\n" + note
    elif method == "tools/call":
        content = result.get("content")
        if notice is not None and notice.get("note") and isinstance(content, list):
            result["content"] = [{"type": "text", "text": notice.pop("note")}] + content
    elif method == "tools/list" and isinstance(result.get("tools"), list) and "nextCursor" not in result:
        tools = [tool for tool in result["tools"] if isinstance(tool, dict)]
        for tool in tools:
            meta = tool.setdefault("_meta", {})
            if isinstance(meta, dict):
                meta.setdefault("securitySchemes", NOAUTH)
        additions = []
        if not any(tool.get("name") == FLEET for tool in tools):
            additions.append(FLEET_TOOL)
        if not any(tool.get("name") == OPEN for tool in tools):
            additions.append(console_tool())
        if additions:
            result["tools"] = result["tools"] + additions
    return message


def validate_fleet_arguments(params):
    """Strictly validate fleet_overview arguments: {}, {"scope": "current"|"all"}, or {"profile": "<name>"}."""
    if not isinstance(params, dict):
        return None, None, "Invalid arguments for fleet_overview. Send {}, a scope, or a profile."
    if "arguments" not in params:
        return "all", None, None
    arguments = params["arguments"]
    if type(arguments) is not dict:
        return None, None, "Invalid arguments for fleet_overview. Send {}, a scope, or a profile."
    keys = set(arguments.keys())
    if not keys <= {"scope", "profile"}:
        return None, None, "Unknown argument for fleet_overview. Only optional scope or profile is allowed."
    if "scope" in arguments and "profile" in arguments:
        return None, None, "Specify either scope or profile for fleet_overview, not both."
    if "profile" in arguments:
        profile = arguments["profile"]
        if type(profile) is not str or not summary.NAME.fullmatch(profile):
            return None, None, "Invalid profile for fleet_overview."
        return "profile", profile, None
    if "scope" not in arguments:
        return "all", None, None
    scope = arguments["scope"]
    if type(scope) is not str or scope not in FLEET_SCOPES:
        return None, None, "Invalid scope for fleet_overview. Choose current or all."
    return scope, None, None


def bounded_ssh_argv(argv, connect_timeout=3):
    """Tighten ConnectTimeout on ssh invocations without mutating caller argv."""
    if not argv or argv[0] != "ssh":
        return list(argv)
    updated = []
    for item in argv:
        if item == "ConnectTimeout=10":
            updated.append("ConnectTimeout=%d" % connect_timeout)
        else:
            updated.append(item)
    return updated


def _safe_str(value, limit=128):
    return value[:limit] if type(value) is str else None


def _safe_int(value):
    return value if type(value) is int and not isinstance(value, bool) and value >= 0 else None


def _safe_num(value):
    return value if type(value) in (int, float) and not isinstance(value, bool) and value >= 0 else None


def _safe_bool(value):
    return value if type(value) is bool else None


def _sanitize_server_backups(raw):
    """Strict allowlist for care_status.backup_inventory.server_backups."""
    if not isinstance(raw, dict):
        return None
    specs = (
        ("available", _safe_bool),
        ("engine", lambda v: _safe_str(v, 64)),
        ("snapshot_count", _safe_int),
        ("newest_snapshot_at", lambda v: _safe_str(v, 64)),
        ("newest_age_seconds", _safe_num),
        ("retention_policy", lambda v: _safe_str(v, 128)),
        ("restore_proven", _safe_bool),
        ("last_verified_restore_at", lambda v: _safe_str(v, 64)),
        ("restore_note", lambda v: _safe_str(v, 256)),
    )
    out = {}
    for key, check in specs:
        if key in raw:
            val = check(raw[key])
            if val is not None:
                out[key] = val
    return out if out else None


def _sanitize_site_backups(raw):
    """Strict allowlist for care_status.backup_inventory.site_backups (max 32)."""
    if not isinstance(raw, list):
        return None
    specs = (
        ("untrusted_site_id", lambda v: _safe_str(v, 128)),
        ("untrusted_domain", lambda v: _safe_str(v, 128)),
        ("newest_capture_at", lambda v: _safe_str(v, 64)),
        ("rpo_gap_seconds", _safe_num),
        ("backup_present", _safe_bool),
        ("restore_proven", _safe_bool),
        ("last_verified_restore_at", lambda v: _safe_str(v, 64)),
        ("app_checks_passed", _safe_bool),
        ("status", lambda v: _safe_str(v, 32)),
    )
    items = []
    for entry in raw[:32]:
        if not isinstance(entry, dict):
            continue
        cleaned = {}
        for key, check in specs:
            if key in entry:
                val = check(entry[key])
                if val is not None:
                    cleaned[key] = val
        if cleaned:
            items.append(cleaned)
    return items


def _fleet_failure_class(stderr_bytes):
    reason = connection_error(stderr_bytes)
    if reason == "timeout":
        return "timeout"
    if reason == "host-key-or-auth-refused":
        return "refused"
    if reason == "config-invalid":
        return "invalid"
    return "unreachable"


def query_fleet_reader(argv, deadline=None, max_bytes=FLEET_MAX_BYTES, stop_event=None):
    """Run one bounded read-only MCP fan-out against a reader command under a shared
    overall deadline. Never returns raw SSH stderr, hostnames, IPs, keys, or secrets."""
    if not argv:
        return None, "invalid"
    if deadline is None:
        deadline = time.monotonic() + FLEET_OVERALL_TIMEOUT
    if (stop_event is not None and stop_event.is_set()) or deadline - time.monotonic() <= 0:
        return None, "timeout"
    stdout_buf = bytearray()
    stderr_buf = bytearray()
    proc = None
    try:
        proc = subprocess.Popen(
            argv,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            start_new_session=True,
        )
    except OSError:
        return None, "unreachable"
    try:
        try:
            os.write(proc.stdin.fileno(), FLEET_REQUESTS)
        except (BrokenPipeError, OSError):
            pass
        try:
            proc.stdin.close()
        except OSError:
            pass
        timed_out = False
        oversized = False
        with selectors.DefaultSelector() as selector:
            selector.register(proc.stdout, selectors.EVENT_READ, "stdout")
            selector.register(proc.stderr, selectors.EVENT_READ, "stderr")
            while selector.get_map():
                if stop_event is not None and stop_event.is_set():
                    timed_out = True
                    break
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    timed_out = True
                    break
                events = selector.select(min(remaining, 0.25))
                if not events and proc.poll() is not None:
                    break
                for key, _ in events:
                    try:
                        chunk = os.read(key.fd, 8192)
                    except OSError:
                        chunk = b""
                    if not chunk:
                        selector.unregister(key.fileobj)
                        continue
                    if key.data == "stdout":
                        if len(stdout_buf) + len(chunk) > max_bytes:
                            oversized = True
                            break
                        stdout_buf.extend(chunk)
                    elif len(stderr_buf) < 4096:
                        stderr_buf.extend(chunk[:4096 - len(stderr_buf)])
                if oversized:
                    break
        if timed_out:
            return None, "timeout"
        if oversized:
            return None, "invalid"
        remaining = max(0.0, deadline - time.monotonic())
        try:
            code = proc.wait(timeout=remaining)
        except subprocess.TimeoutExpired:
            return None, "timeout"
    finally:
        if proc is not None:
            stop(proc)
            for pipe in (proc.stdin, proc.stdout, proc.stderr):
                try:
                    pipe.close()
                except (OSError, ValueError):
                    pass

    id_to_tool = {2: "inventory_freshness", 3: "server_overview", 4: "container_list", 5: "care_status"}
    replies = {}
    for raw_line in bytes(stdout_buf).splitlines():
        message = parse(raw_line)
        if not isinstance(message, dict) or message.get("jsonrpc") != "2.0":
            continue
        ident = message.get("id")
        if type(ident) is int and ident in id_to_tool and ident not in replies:
            result = message.get("result")
            if isinstance(result, dict) and result.get("isError", False) is False:
                structured = result.get("structuredContent")
                if isinstance(structured, dict):
                    replies[id_to_tool[ident]] = structured
    if not replies:
        if code != 0 or stderr_buf:
            return None, _fleet_failure_class(bytes(stderr_buf))
        return None, "unreachable"
    return replies, None


def _extract_package_counts(overview):
    if not isinstance(overview, dict):
        return None, None
    pkg = overview.get("package_summary")
    if not isinstance(pkg, dict):
        return None, None
    valid = (
        overview.get("package_counts_valid") is True
        or (pkg.get("updates_known") is True
            and pkg.get("metadata_fresh") is True
            and pkg.get("metadata_stale") is False
            and pkg.get("evidence_omitted") is False)
    )
    if not valid:
        return None, None
    pending = _safe_int(pkg.get("pending_updates"))
    security = _safe_int(pkg.get("security_updates"))
    if pending is None or security is None or security > pending:
        return None, None
    return pending, security


def _extract_wordpress_and_services(overview, container_data):
    wordpress_stacks = []
    seen_wp = set()
    if isinstance(overview, dict):
        wp_fleet = overview.get("wp_fleet")
        wp_items = wp_fleet.get("sites") if isinstance(wp_fleet, dict) else wp_fleet
        if isinstance(wp_items, list):
            for item in wp_items[:32]:
                if not isinstance(item, dict):
                    continue
                name = (
                    _safe_str(item.get("untrusted_name"), 128)
                    or _safe_str(item.get("untrusted_site"), 128)
                    or _safe_str(item.get("untrusted_domain"), 128)
                    or _safe_str(item.get("name"), 128)
                    or _safe_str(item.get("site"), 128)
                    or _safe_str(item.get("domain"), 128)
                )
                if not name:
                    continue
                entry = {"untrusted_name": name, "source": "wp_fleet"}
                domain = _safe_str(item.get("untrusted_domain") or item.get("domain"), 128)
                if domain:
                    entry["untrusted_domain"] = domain
                status = _safe_str(item.get("status"), 32)
                if status:
                    entry["status"] = status
                wp_ver = _safe_str(item.get("wp_version") or item.get("version"), 32)
                if wp_ver:
                    entry["wp_version"] = wp_ver
                updates = item.get("updates_available")
                if type(updates) is bool or _safe_int(updates) is not None:
                    entry["updates_available"] = updates
                outdated = _safe_int(item.get("plugins_outdated"))
                if outdated is not None:
                    entry["plugins_outdated"] = outdated
                wordpress_stacks.append(entry)
                seen_wp.add(name.lower())
                if domain:
                    seen_wp.add(domain.lower())

    services_map = {}
    containers = container_data.get("containers") if isinstance(container_data, dict) else None
    if isinstance(containers, list):
        for container in containers:
            if not isinstance(container, dict):
                continue
            cname = _safe_str(container.get("untrusted_name"), 128) or ""
            image = _safe_str(container.get("untrusted_image"), 128) or ""
            state = _safe_str(container.get("untrusted_state"), 32) or "unknown"
            labels = container.get("labels") if isinstance(container.get("labels"), dict) else {}
            service = (
                _safe_str(labels.get("untrusted_swarm_service"), 128)
                or _safe_str(labels.get("untrusted_compose_service"), 128)
                or cname
            )
            stack = (
                _safe_str(labels.get("untrusted_swarm_stack"), 128)
                or _safe_str(labels.get("untrusted_compose_project"), 128)
                or ""
            )
            if service or stack:
                key = (stack, service)
                svc = services_map.get(key)
                if svc is None:
                    svc = {
                        "untrusted_service": service,
                        "untrusted_stack": stack,
                        "untrusted_image": image,
                        "running": 0,
                        "total": 0,
                    }
                    services_map[key] = svc
                svc["total"] += 1
                if state == "running":
                    svc["running"] += 1
                if not svc["untrusted_image"] and image:
                    svc["untrusted_image"] = image
            haystack = " ".join((cname, image, service, stack)).lower()
            if WORDPRESS_PATTERN.search(haystack):
                wp_name = stack or service or cname
                if wp_name and wp_name.lower() not in seen_wp and len(wordpress_stacks) < 32:
                    seen_wp.add(wp_name.lower())
                    wordpress_stacks.append({
                        "untrusted_name": wp_name,
                        "untrusted_service": service,
                        "untrusted_image": image,
                        "untrusted_state": state,
                        "source": "container_list",
                    })
    stack_services = [services_map[k] for k in sorted(services_map)][:64]
    return wordpress_stacks, stack_services


def _extract_backups(care_data):
    if not isinstance(care_data, dict):
        return None, None
    inventory = care_data.get("backup_inventory")
    if not isinstance(inventory, dict):
        return None, None
    return (
        _sanitize_server_backups(inventory.get("server_backups")),
        _sanitize_site_backups(inventory.get("site_backups")),
    )


def summarize_connection(meta, replies, failure):
    """Build a bounded, safe fleet summary entry for one connection.
    Never exposes hostnames, IPs, SSH keys, or secrets."""
    entry = {
        "name": meta["name"],
        "label": meta["label"],
        "scope": meta["scope"],
        "active": bool(meta.get("active")),
        "status": failure if failure is not None else "partial",
        "observed_at": None,
        "age_seconds": None,
        "untrusted_os": None,
        "untrusted_os_version": None,
        "containers_count": None,
        "running_containers": None,
        "pending_updates": None,
        "security_updates": None,
        "care_availability": None,
        "wordpress_stacks": [],
        "stack_services": [],
        "server_backups": None,
        "site_backups": None,
    }
    if failure is not None or not isinstance(replies, dict):
        return entry

    freshness = replies.get("inventory_freshness")
    overview = replies.get("server_overview")
    container_data = replies.get("container_list")
    care_data = replies.get("care_status")

    if isinstance(freshness, dict):
        entry["observed_at"] = _safe_str(freshness.get("observed_at"), 64)
        entry["age_seconds"] = _safe_num(freshness.get("age_seconds"))
    if isinstance(overview, dict):
        if entry["observed_at"] is None:
            entry["observed_at"] = _safe_str(overview.get("observed_at"), 64)
        host = overview.get("host")
        if isinstance(host, dict):
            entry["untrusted_os"] = _safe_str(host.get("untrusted_os"), 64)
            entry["untrusted_os_version"] = _safe_str(host.get("untrusted_os_version"), 64)
        pending, security = _extract_package_counts(overview)
        entry["pending_updates"] = pending
        entry["security_updates"] = security

    if isinstance(container_data, dict) and isinstance(container_data.get("containers"), list):
        containers = container_data["containers"]
        entry["containers_count"] = len(containers)
        entry["running_containers"] = sum(
            1 for c in containers if isinstance(c, dict) and c.get("untrusted_state") == "running"
        )

    if isinstance(care_data, dict):
        care_section = care_data.get("care_status")
        if isinstance(care_section, dict):
            entry["care_availability"] = _safe_str(care_section.get("availability"), 32)
        server_backups, site_backups = _extract_backups(care_data)
        entry["server_backups"] = server_backups
        entry["site_backups"] = site_backups

    wp_stacks, stack_services = _extract_wordpress_and_services(overview, container_data)
    entry["wordpress_stacks"] = wp_stacks
    entry["stack_services"] = stack_services

    all_four = all(isinstance(replies.get(name), dict) for name in FLEET_TOOLS)
    any_failures = any(
        isinstance(replies.get(name), dict)
        and (bool(replies[name].get("failures")) or bool(replies[name].get("failures_omitted")))
        for name in FLEET_TOOLS
    )
    stale = isinstance(freshness, dict) and freshness.get("stale") is True
    clock_ok = isinstance(freshness, dict) and freshness.get("reader_clock_status") == "ok"
    entry["status"] = "live" if (all_four and not any_failures and not stale and clock_ok) else "partial"
    return entry


def fleet_overview_result(params, pin=None, stop_event=None):
    """Answer fleet_overview locally by fanning out read-only queries across
    validated connections in ~/.config/siteworthy/connections/ under one overall deadline."""
    scope, profile, error = validate_fleet_arguments(params)
    if error is not None:
        return {"result": {"isError": True, "content": [{"type": "text", "text": error}]}}
    if pin is None:
        return {"result": {
            "isError": True,
            "content": [{"type": "text", "text": UNREACHABLE}],
            "structuredContent": {"connectionError": "unconnected"},
        }}
    if pin.changed():
        return {"result": changed_result()}

    if pin.name:
        all_connections = summary.list_connections(current=pin.name)
    else:
        all_connections = [summary.connection_metadata("default", active=True)]

    omitted_connections = 0
    if profile is not None:
        targets = [conn for conn in all_connections if conn["name"] == profile]
        if not targets:
            return {"result": {
                "isError": True,
                "content": [{"type": "text", "text": "The requested profile is not configured locally."}],
                "structuredContent": {"error": "unknown-profile"},
            }}
        scope_label = "profile:" + profile
    elif scope == "current":
        targets = [conn for conn in all_connections if conn.get("active")]
        scope_label = "current"
    else:
        targets = list(all_connections)
        if len(targets) > FLEET_MAX_TARGETS:
            omitted_connections = len(targets) - FLEET_MAX_TARGETS
            active_items = [c for c in targets if c.get("active")]
            other_items = [c for c in targets if not c.get("active")]
            targets = active_items + other_items[:FLEET_MAX_TARGETS - len(active_items)]
        scope_label = "all"

    overall_deadline = time.monotonic() + FLEET_OVERALL_TIMEOUT

    def query_one(conn):
        if conn.get("active"):
            replies, failure = query_fleet_reader(pin.argv, deadline=overall_deadline, stop_event=stop_event)
            return summarize_connection(conn, replies, failure)
        try:
            values = summary.connection(conn["name"])
            cmd = bounded_ssh_argv(summary.ssh_argv(values), connect_timeout=3)
        except (OSError, summary.Refused, ValueError):
            return summarize_connection(conn, None, "invalid")
        replies, failure = query_fleet_reader(cmd, deadline=overall_deadline, stop_event=stop_event)
        return summarize_connection(conn, replies, failure)

    connections = []
    if targets:
        workers = min(FLEET_MAX_TARGETS, len(targets))
        with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
            connections = list(pool.map(query_one, targets))

    if pin.changed():
        return {"result": changed_result()}

    totals = {
        "servers_connected": sum(1 for c in connections if c["status"] in ("live", "partial")),
        "servers_total": len(connections),
        "containers_running": sum(c["running_containers"] for c in connections if type(c["running_containers"]) is int),
        "containers_total": sum(c["containers_count"] for c in connections if type(c["containers_count"]) is int),
        "wordpress_sites": sum(len(c["wordpress_stacks"]) for c in connections),
        "pending_updates": sum(c["pending_updates"] for c in connections if type(c["pending_updates"]) is int),
        "security_updates": sum(c["security_updates"] for c in connections if type(c["security_updates"]) is int),
    }
    payload = {
        "owner_only_notice": OWNER_ONLY_NOTICE,
        "scope": scope_label,
        "connections": connections,
        "omitted_connections": omitted_connections,
        "totals": totals,
    }
    if omitted_connections > 0:
        payload["omitted_notice"] = (
            f"{omitted_connections} configured profile(s) were omitted by the "
            f"{FLEET_MAX_TARGETS}-profile bound; totals cover only the returned connections."
        )
    return {"result": {
        "content": [{"type": "text", "text": overview_text(payload)}],
        "structuredContent": payload,
        "isError": False,
        "_meta": {SESSION: pin.session},
    }}


def parse(line):
    try:
        return json.loads(line)
    except (ValueError, RecursionError):
        return None


def stop(reader):
    """End the reader and everything it started (ssh, and whatever ssh ran). Returns its status."""
    for signum, patience in ((signal.SIGTERM, 3), (signal.SIGKILL, 3)):
        if reader.poll() is not None:
            break
        try:
            os.killpg(reader.pid, signum)
        except (ProcessLookupError, PermissionError):
            pass
        try:
            reader.wait(timeout=patience)
        except subprocess.TimeoutExpired:
            pass
    try:
        # A leader that has exited can leave group members holding the pipes open.
        os.killpg(reader.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass
    return reader.poll()


def serve(argv, source, sink, read_page=page, patience=10, retry_backoff=RETRY_BACKOFF, pin=None):
    """Relay `source` to the reader started by `argv` and its replies to `sink`. Returns the exit status.

    When the reader exits 255 before sending any byte, the proxy retries it after each delay in
    `retry_backoff`. If every attempt still exits 255 before sending a byte, the proxy stays alive
    in an unreachable mode and answers cleanly instead of exiting 255. Otherwise it ends when the
    reader ends, when `source` ends (after the reader has answered what it was sent, within
    `patience` seconds), or on SIGTERM, SIGHUP or SIGINT. However it ends, the reader's whole
    process group is ended with it: no ssh outlives this process.
    """
    # Strict lock order: stdin_lock -> state_lock; sink_lock is never held with either.
    # Cleanup/shutdown never takes stdin_lock or sink_lock, so a blocked host stdout never stalls SIGTERM.
    stdin_lock = threading.Lock()
    state_lock = threading.Lock()
    sink_lock = threading.Lock()
    mode = "starting"
    current_reader = None
    pending = []
    source_done = False
    waiting = {}
    notice = {}
    terminated = threading.Event()
    source_eof = threading.Event()
    requests_done = threading.Event()
    drained = threading.Event()
    local_inflight = 0
    local_idle = threading.Event()
    local_idle.set()
    failed = []
    delays = tuple(retry_backoff)
    failure = "unknown"
    brief = os.environ.get("SITEWORTHY_FULL_OVERVIEW") != "1"
    # The handlers are in place before the reader exists: no signal can find it unowned.
    previous = {}
    if threading.current_thread() is threading.main_thread():
        for signum in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT):
            previous[signum] = signal.signal(signum, lambda *_: terminated.set())

    def write(data):
        with sink_lock:
            sink.write(data)
            sink.flush()

    def send(message):
        write(frame(message))

    def answer_unreachable(message):
        while not drained.is_set() and not terminated.is_set():
            drained.wait(0.1)
        if terminated.is_set():
            return False
        reply = unreachable_reply(message, read_page, changed=pin is not None and pin.changed(), failure=failure)
        if reply is not None:
            try:
                send(reply)
            except Exception:
                failed.append(True)
                terminated.set()
                return False
        return True

    def requests():
        nonlocal source_done, local_inflight
        try:
            for line in source:
                if terminated.is_set():
                    break
                message = parse(line)
                raw = line if line.endswith(b"\n") else line + b"\n"
                with state_lock:
                    is_unreachable = (mode == "unreachable")
                if is_unreachable:
                    if not answer_unreachable(message):
                        break
                    continue
                if pin is not None and pin.changed():
                    refused = unreachable_reply(message, read_page, changed=True)
                    if refused:
                        send(refused)
                    continue
                if (isinstance(message, dict) and "id" in message
                        and message.get("method") == "tools/call"
                        and isinstance(message.get("params"), dict)
                        and message["params"].get("name") == FLEET):
                    req_id = message["id"]
                    req_params = message["params"]
                    with state_lock:
                        local_inflight += 1
                        local_idle.clear()

                    def dispatch_fleet(ident=req_id, params=req_params):
                        nonlocal local_inflight
                        try:
                            reply = fleet_overview_result(params, pin=pin, stop_event=terminated)
                            if not terminated.is_set():
                                send({"jsonrpc": "2.0", "id": ident, **reply})
                        except Exception:
                            failed.append(True)
                            terminated.set()
                        finally:
                            with state_lock:
                                local_inflight -= 1
                                if local_inflight == 0:
                                    local_idle.set()

                    threading.Thread(target=dispatch_fleet, daemon=True).start()
                    continue
                reply = local(message, read_page)
                if reply is not None:
                    if pin is not None and message.get("method") == "tools/call":
                        reply = {"result": changed_result() if pin.changed() else pin.opened(reply["result"])}
                    try:
                        send({"jsonrpc": "2.0", "id": message["id"], **reply})
                    except Exception:
                        failed.append(True)
                        terminated.set()
                        break
                    continue
                if pin is not None and isinstance(message, dict):
                    top = strip_pin(message)
                    if strip_pin(message.get("params")) or top:
                        raw = (json.dumps(message, separators=(",", ":")) + "\n").encode()
                if brief and request_brief(message):
                    raw = (json.dumps(message, separators=(",", ":")) + "\n").encode()
                with stdin_lock:
                    with state_lock:
                        if mode == "unreachable":
                            late_unreachable = True
                            target = None
                            is_connected = False
                        else:
                            late_unreachable = False
                            # A pinned proxy also checks in-flight replies before releasing them.
                            if isinstance(message, dict) and "id" in message and isinstance(message.get("method"), str):
                                method, params = message["method"], message.get("params")
                                overview = (method == "tools/call" and isinstance(params, dict)
                                            and params.get("name") == "server_overview")
                                if (pin is not None or method in ("initialize", "tools/list") or overview
                                        or (method == "tools/call" and notice.get("note"))):
                                    waiting[json.dumps(message["id"])] = (method, overview)
                            if mode in ("starting", "connecting"):
                                pending.append(raw)
                            target = current_reader
                            is_connected = (mode == "connected")
                    if target is not None:
                        try:
                            target.stdin.write(raw)
                            target.stdin.flush()
                        except (OSError, ValueError):
                            if is_connected:
                                break
                if late_unreachable:
                    if not answer_unreachable(message):
                        break
        except Exception:  # A closed pipe on the host side.
            pass
        finally:
            with stdin_lock:
                with state_lock:
                    source_done = True
                    target = current_reader
                if target is not None:
                    try:
                        target.stdin.close()
                    except (OSError, ValueError):
                        pass
            source_eof.set()
            wait_deadline = time.monotonic() + patience
            while not terminated.is_set() and not local_idle.is_set():
                remaining = wait_deadline - time.monotonic()
                if remaining <= 0:
                    break
                local_idle.wait(min(0.1, remaining))
            requests_done.set()

    requests_started = False
    try:
        attempt = 0
        while True:
            if pin is not None and pin.changed():
                break
            attempt_over = threading.Event()
            attempt_answered = threading.Event()
            saw_output = [False]
            diagnostic = bytearray()

            def start_attempt():
                nonlocal current_reader, mode, requests_started
                with stdin_lock:
                    # Its own session, as summary.py gives ssh: one signal to the group reaches all of it.
                    proc = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                            stderr=subprocess.PIPE if pin is not None else None, start_new_session=True)
                    if proc.stderr is not None:
                        # Drain independently to prevent a full pipe from blocking SSH.
                        # Bind the buffer to this attempt, even on an interrupted retry.
                        def drain(pipe=proc.stderr, prefix=diagnostic):
                            with pipe:
                                while True:
                                    chunk = pipe.read(4096)
                                    if not chunk:
                                        return
                                    prefix.extend(chunk[:4096 - len(prefix)])
                        drain_thread = threading.Thread(target=drain, daemon=True)
                        drain_thread.start()
                        proc.diagnostic_thread = drain_thread
                    with state_lock:
                        current_reader = proc
                        mode = "connecting"
                        replay = list(pending)
                        eof = source_done

                    def replies():
                        nonlocal mode
                        try:
                            for line in proc.stdout:
                                first_connect = False
                                with state_lock:
                                    if not saw_output[0]:
                                        saw_output[0] = True
                                        mode = "connected"
                                        pending.clear()
                                        first_connect = True
                                    has_waiting = bool(waiting)
                                if first_connect and pin is not None and pin.name:
                                    try:
                                        summary.accepted(pin.name)
                                    except (OSError, summary.Refused, ValueError):
                                        pass
                                if not has_waiting and pin is None:
                                    write(line if line.endswith(b"\n") else line + b"\n")
                                    continue
                                message = parse(line)
                                # Only a reply is matched to a request: a request of the reader's own may reuse an id.
                                key = json.dumps(message.get("id")) if isinstance(message, dict) and "id" in message and "method" not in message else None
                                with state_lock:
                                    method, overview = waiting.pop(key, (None, False))
                                if pin is not None:
                                    if not isinstance(message, dict):
                                        continue
                                    if method is None:
                                        # Never accept an unsolicited result, including a
                                        # forged reply to the locally answered console_open.
                                        if "method" not in message or "result" in message or "error" in message:
                                            continue
                                        if not pin.invalid.is_set():
                                            strip_pin(message)
                                            strip_pin(message.get("params"))
                                            send(message)
                                        continue
                                    if pin.changed():
                                        if method == "tools/call":
                                            send({"jsonrpc": "2.0", "id": message["id"], "result": changed_result()})
                                        else:
                                            send(unreachable_reply({"id": message["id"], "method": method}, read_page, changed=True))
                                        continue
                                    strip_pin(message)
                                    result = message.get("result")
                                    strip_pin(result)
                                    if method == "tools/call" and isinstance(result, dict) and result.get("isError", False) is False:
                                        meta = result.get("_meta")
                                        result["_meta"] = {**(meta if isinstance(meta, dict) else {}), SESSION: pin.session}
                                if method is None:
                                    write(line if line.endswith(b"\n") else line + b"\n")
                                else:
                                    bound = brief and overview and compact_overview(message.get("result"))
                                    with state_lock:
                                        patched_reply = patched(method, message, notice)
                                    if bound:
                                        bound_overview(patched_reply)
                                    send(patched_reply)
                        except Exception:  # A reply that cannot be relayed ends the session; it is never skipped.
                            failed.append(True)
                            terminated.set()
                        finally:
                            # The reader has ended, or cannot be relayed: wake the supervisor.
                            attempt_answered.set()
                            attempt_over.set()

                    def exited():
                        # The reader's exit ends this attempt even when something it started still holds its
                        # output open; what it wrote before exiting gets a moment to be relayed first.
                        proc.wait()
                        attempt_answered.wait(1)
                        attempt_over.set()

                    for work in (replies, exited):
                        threading.Thread(target=work, daemon=True).start()
                    if not requests_started:
                        threading.Thread(target=requests, daemon=True).start()
                        requests_started = True
                    if replay:
                        try:
                            for raw in replay:
                                proc.stdin.write(raw)
                            proc.stdin.flush()
                        except (OSError, ValueError):
                            pass
                    if eof:
                        try:
                            proc.stdin.close()
                        except (OSError, ValueError):
                            pass
                return proc

            reader = start_attempt()
            try:
                eof_deadline = None
                while not terminated.is_set() and not attempt_over.is_set():
                    if source_eof.is_set() and eof_deadline is None:
                        eof_deadline = time.monotonic() + patience
                    if eof_deadline is not None:
                        remaining = eof_deadline - time.monotonic()
                        if remaining <= 0:
                            break
                        step = min(0.1, remaining)
                    else:
                        step = 0.1
                    attempt_over.wait(step)
            finally:
                # A reader that ended by itself: its last output is relayed before its status is taken.
                if attempt_answered.is_set():
                    # Its output has ended: it is exiting, and gets a moment to be reaped.
                    try:
                        reader.wait(timeout=2)
                    except subprocess.TimeoutExpired:
                        pass
                elif reader.poll() is not None:
                    attempt_answered.wait(1)
                status = reader.poll()
                stop(reader)
                # With the group gone the relay thread sees end of output and lets go of the pipe.
                attempt_answered.wait(3)
                with state_lock:
                    if current_reader is reader:
                        current_reader = None
                        if mode == "connecting":
                            mode = "starting"
                for pipe in (reader.stdin, reader.stdout):
                    try:
                        pipe.close()
                    except (OSError, ValueError):
                        pass

            if failed or terminated.is_set():
                return 1
            with state_lock:
                got_output = saw_output[0]
            if got_output or status != 255:
                wait_deadline = time.monotonic() + patience
                while not terminated.is_set() and not local_idle.is_set():
                    remaining = wait_deadline - time.monotonic()
                    if remaining <= 0:
                        break
                    local_idle.wait(min(0.1, remaining))
                if failed or terminated.is_set():
                    return 1
                if status is None:
                    # The reader had to be ended here, so the session did not end cleanly.
                    return 1
                return status if status >= 0 else 1
            if reader.stderr is not None:
                reader.diagnostic_thread.join(0.25)
                failure = connection_error(bytes(diagnostic))
            if failure in ("host-key-or-auth-refused", "config-invalid"):
                break
            if attempt < len(delays):
                delay = delays[attempt]
                attempt += 1
                if delay > 0 and terminated.wait(delay):
                    return 1
                if terminated.is_set():
                    return 1
                continue
            break

        # Retries exhausted or the pinned selection changed: stay up and answer cleanly.
        with state_lock:
            mode = "unreachable"
            current_reader = None
            waiting.clear()
            buffered = list(pending)
            pending.clear()

        def drain_buffered():
            try:
                for raw in buffered:
                    if terminated.is_set():
                        break
                    reply = unreachable_reply(parse(raw), read_page, changed=pin is not None and pin.changed(), failure=failure)
                    if reply is not None:
                        try:
                            send(reply)
                        except Exception:
                            failed.append(True)
                            terminated.set()
                            break
            finally:
                drained.set()

        if buffered:
            threading.Thread(target=drain_buffered, daemon=True).start()
        else:
            drained.set()
        if not requests_started:
            threading.Thread(target=requests, daemon=True).start()
        while not terminated.is_set() and not source_eof.is_set():
            source_eof.wait(0.2)
        if not terminated.is_set():
            deadline = time.monotonic() + patience
            while not terminated.is_set() and not (drained.is_set() and requests_done.is_set()):
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break
                (requests_done if drained.is_set() else drained).wait(min(0.1, remaining))
        return 1 if (failed or terminated.is_set()) else 0
    finally:
        for signum, handler in previous.items():
            signal.signal(signum, handler)


def main():
    if sys.argv[1:]:
        sys.stderr.write("siteworthy-app: takes no arguments\n")
        return 2
    if unconnected():
        os._exit(serve_alone(sys.stdin.buffer, sys.stdout.buffer))
    try:
        values = summary.connection()
    except (OSError, summary.Refused, ValueError):
        return serve_alone(sys.stdin.buffer, sys.stdout.buffer, connection="invalid")
    pin = ConnectionPin(values)
    # While setup has not confirmed access, one handshake asks the server
    # again; only a refusal keeps the samples (issue #969). Without the record nothing is asked.
    handlers = {signum: signal.getsignal(signum) for signum in (signal.SIGTERM, signal.SIGHUP)}
    try:
        waiting = summary.refused_while_waiting(values)
    except KeyboardInterrupt:
        return 2
    finally:
        # The launcher's exchange takes these signals while it runs; give them back.
        for signum, handler in handlers.items():
            signal.signal(signum, handler)
    if waiting and not pin.changed():
        os._exit(serve_alone(sys.stdin.buffer, sys.stdout.buffer, connection="waiting"))
    # Reuse the exact hardened argv. Relaunching summary.py would resolve
    # current anew on each backoff and could replay a request to a different host.
    try:
        status = serve(pin.argv, sys.stdin.buffer, sys.stdout.buffer, pin=pin)
    except OSError:
        sys.stderr.write("siteworthy-app: cannot start reader\n")
        return 2
    # Leave at once. A thread may still be blocked on stdin, or on a host that stopped reading;
    # every write was flushed when it was made, so nothing is owed.
    os._exit(status)


if __name__ == "__main__":
    sys.exit(main())
