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
import importlib.util
import json
import os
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
KNOWN_TOOLS = frozenset(summary.CHECK_TOOLS) | {OPEN}
# Delays (seconds) before each retry when the reader exits 255 before sending any byte.
RETRY_BACKOFF = (0.5, 1.5)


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
        # App-only metadata. Never add a connection to content, the model's
        # structured result, an error, the reader's arguments or instructions.
        meta = {SESSION: self.session}
        if self.name:
            meta[CONNECTION] = self.name
        return dict(result, _meta=meta)


def strip_pin(obj):
    """Reserve both metadata fields for this proxy, in either direction."""
    meta = obj.get("_meta") if isinstance(obj, dict) else None
    if isinstance(meta, dict) and (CONNECTION in meta or SESSION in meta):
        meta.pop(CONNECTION, None)
        meta.pop(SESSION, None)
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
        if not any(tool.get("name") == OPEN for tool in tools):
            result["tools"] = result["tools"] + [console_tool()]
    return message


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
        nonlocal source_done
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
                                with state_lock:
                                    if not saw_output[0]:
                                        saw_output[0] = True
                                        mode = "connected"
                                        pending.clear()
                                    has_waiting = bool(waiting)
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
