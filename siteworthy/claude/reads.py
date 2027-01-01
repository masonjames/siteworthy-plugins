"""One read from the terminal, through the connection this computer already has (issue #1403).

  siteworthy-mcp --call <tool> [--arg key=value]...   one reader tool, printed as JSON
  siteworthy-mcp --reader-tools                       what an agent can ask, with sizes
  siteworthy-mcp incidents | sites | receipts         the common reads as plain text
  siteworthy-mcp --wait <receipt or check> [--for <minutes>]

The same connection file, SSH options and forced reader as the MCP server, and
nothing more: the reader decides what it answers and what it refuses. SSH's own
words are never printed. Server text goes out as ASCII JSON, or as plain text
with every unprintable character replaced, so it cannot drive the terminal.

Exit 0: answered. 1: no answer, or the reader refused. 2: wrong arguments.
3: --wait ended with no receipt.
"""
import importlib.util
import json
import os
from pathlib import Path
import re
import shlex
import sys
import time

sys.dont_write_bytecode = True  # the plugin tree must stay free of __pycache__
_SPEC = importlib.util.spec_from_file_location("siteworthy_launcher", Path(__file__).resolve().with_name("summary.py"))
launcher = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(launcher)

LAUNCHER = "sh " + shlex.quote(str(Path(__file__).resolve().parent.parent / "scripts/siteworthy-mcp"))
TOOL = re.compile(r"[a-z][a-z0-9_]{0,63}")
ARGUMENT = re.compile(r"([a-z][a-z0-9_]{0,63})=(.*)", re.S)
# Digits in these stay text. Any other whole number is sent as a number.
TEXT_ARGUMENTS = ("id", "cursor", "site")
MAX_REQUEST = 8192  # one write to ssh's stdin must not block
MAX_ANSWER = 4 * 1024 * 1024  # host_packages {} is up to 1 MiB, sent as text and as structure
READ_SECONDS = 30
RECEIPT = re.compile(r"[0-9a-f]{12,64}")
# What a receipt can be of: the kinds the reader lists (internal/mcp/receipt_entries.go).
CHECKS = ("backup-check", "recovery-check", "rehearsal", "update-applied", "post-apply-verification",
          "recovery-point-verified", "recovery-attempted", "reconciled")
WAIT_MINUTES, MAX_WAIT_MINUTES = 10, 120
# A check completes a little before its receipt is recorded. When the first read could
# not list the log, a receipt this much older than the wait can be the one waited for.
RECORDING_SECONDS = 300
POLL_SECONDS = 60  # each read verifies the whole receipt log again; the reader asks for one a minute


class Fault(Exception):
    """One line for the person, with the exit status."""

    def __init__(self, line, status=1, lost=False):
        super().__init__(line)
        self.status = status
        self.lost = lost  # the next read can still work, so --wait goes on


def clean(value, limit=200):
    """Server text for a terminal: one bounded line of printable characters."""
    if type(value) is not str:
        return "not known"
    return "".join(c if c.isprintable() else "?" for c in value[:limit]) + ("…" if len(value) > limit else "")


def words(value):
    """A fixed-vocabulary word from the reader, as words."""
    return clean(value, 80).replace("-", " ")


def rows(value):
    if type(value) is not list:
        raise ValueError("rows")
    return [launcher.section(row) for row in value]


# --- One session ---------------------------------------------------------------

def selected():
    try:
        return launcher.connection()
    except FileNotFoundError as missing:
        if not getattr(missing, "connection_name", None):
            raise Fault("this computer is not connected to a server yet. Ask Figaro how to connect it.") from None
        problem = getattr(missing, "unsafe", launcher.UNSAFE)
    except launcher.Refused as refusal:
        problem = str(refusal)
    except (OSError, ValueError):
        problem = launcher.UNSAFE
    raise Fault(f"connection file refused ({problem}). Run {LAUNCHER} --check")


def unanswered(code, failure, name):
    passed = launcher.key_passed(name) if code == 255 and failure is None else None
    if passed:
        return f"{passed} Run {LAUNCHER} --server-command, then run the command it prints on the server."
    said = {"start": "cannot start ssh", "deadline": f"no answer within {READ_SECONDS} s",
            "network": "network unreachable or host could not be resolved",
            "limit": "the answer is too large. Ask for less, for example with --arg limit=20"}.get(failure)
    if said is None:
        said = ("SSH failed (host key not trusted, SSH refused or unreachable)" if code == 255
                else "the answer is not from a Siteworthy reader")
    return f"{said}. Run {LAUNCHER} --check"


def ask(method, params=None):
    """The reader's reply to one request: the whole message with "result" or "error"."""
    values = selected()
    name = values.get("name")
    request = {"jsonrpc": "2.0", "id": 2, "method": method, **({"params": params} if params else {})}
    requests = b"".join(json.dumps(message, separators=(",", ":")).encode() + b"\n" for message in (
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
            "protocolVersion": launcher.PROTOCOL, "capabilities": {},
            "clientInfo": {"name": "siteworthy-terminal", "version": "1"}}},
        {"jsonrpc": "2.0", "method": "notifications/initialized"}, request))
    if len(requests) > MAX_REQUEST:
        raise Fault("the arguments are too long", 2)
    code, output, failure = launcher.exchange(launcher.ssh_argv(values), requests,
                                              seconds=READ_SECONDS, limit=MAX_ANSWER)
    try:
        if code != 0 or failure:
            raise ValueError("no answer")
        first, second, rest = output.split(b"\n")
        messages = [launcher.section(json.loads(raw.decode("utf-8"), object_pairs_hook=launcher.unique,
                                                parse_float=launcher.finite, parse_constant=launcher.refuse))
                    for raw in (first, second)]
        if rest or [(m.get("jsonrpc"), m.get("id")) for m in messages] != [("2.0", 1), ("2.0", 2)]:
            raise ValueError("other replies")
        init = launcher.section(messages[0]["result"])
        if launcher.section(init["serverInfo"]).get("name") != "siteworthy":
            raise ValueError("other server")
        launcher.section(messages[1]["result" if "result" in messages[1] else "error"])
    except (KeyError, ValueError, RecursionError):
        raise Fault(unanswered(code, failure, name),
                    lost=not (code == 255 and failure is None and launcher.key_passed(name))) from None
    launcher.accepted(name)
    launcher.keep_key_day(name, launcher.meta_key_day(init))
    warning = launcher.key_warning(launcher.meta_key_day(init))
    if warning:
        print("siteworthy-mcp: " + warning, file=sys.stderr)
    return messages[1]


def call(tool, arguments=None):
    """(the tool's structured answer, whether the tool says it failed)."""
    message = ask("tools/call", {"name": tool, "arguments": arguments or {}})
    if "error" in message:
        data = message["error"].get("data")
        hint = data.get("hint") if type(data) is dict else None
        raise Fault("the reader refused the call: " + clean(hint if hint else message["error"].get("message"), 400))
    result = message["result"]
    try:
        return launcher.section(result["structuredContent"]), result.get("isError", False) is not False
    except (KeyError, ValueError):
        raise Fault("the reader's answer has no data in it") from None


def report(tool):
    """The answer of a tool that a plain-text read shows. A failed read has no list to show."""
    data, failed = call(tool)
    if failed:
        raise Fault(f"{tool} could not answer: {clean(data.get('message'), 400)}")
    return data


def show(value):
    # ASCII only, so no character of a server's text reaches the terminal as itself.
    print(json.dumps(value, indent=2))


# --- The reads -------------------------------------------------------------------

def call_read(args):
    if not args or not TOOL.fullmatch(args[0]):
        raise Fault("name one tool: --call <tool> [--arg key=value]. --reader-tools lists them", 2)
    arguments, rest = {}, args[1:]
    while rest:
        match = ARGUMENT.fullmatch(rest[1]) if rest[0] == "--arg" and len(rest) > 1 else None
        if not match or match[1] in arguments:
            raise Fault("give each argument once, as --arg key=value", 2)
        key, value = match.groups()
        if key not in TEXT_ARGUMENTS:
            value = {"true": True, "false": False}.get(value, value)
            if type(value) is str and re.fullmatch(r"[0-9]{1,9}", value):
                value = int(value)
        arguments[key] = value
        rest = rest[2:]
    data, failed = call(args[0], arguments)
    show(data)
    return 1 if failed else 0


def reader_tools():
    message = ask("tools/list")
    try:
        tools = rows(launcher.section(message["result"])["tools"])
        lines = []
        for tool in tools:
            schema = launcher.section(tool["inputSchema"])
            takes = ", ".join(clean(key, 64) for key in launcher.section(schema.get("properties", {}))) or "no arguments"
            size = len(json.dumps(tool, separators=(",", ":"), ensure_ascii=False).encode("utf-8", "replace"))
            lines.append((clean(launcher.text(tool["name"]), 64), size, takes))
    except (KeyError, ValueError):
        raise Fault("the reader did not list its tools") from None
    print(f"{len(lines)} reader tools. An agent loads {sum(size for _, size, _ in lines)} bytes to know them. All are reads.")
    for name, size, takes in lines:
        print(f"  {name:<22}{size:>6} B  {takes}")
    return 0


def dated(data):
    """When the snapshot was observed, and that it is partial when it is."""
    partial = bool(data.get("failures") or data.get("failures_omitted"))
    clock = data.get("reader_clock_status")
    return ("observed " + clean(data.get("observed_at"), 40) + (" · partial snapshot" if partial else "")
            + ("" if clock == "ok" else " · reader clock not confirmed"))


def incidents():
    data = report("incident_list")
    found = launcher.section(data["incident_list"])
    listed = rows(found["incidents"])
    gaps = launcher.count(found["coverage_gap_count"], 10 ** 6)
    if listed:
        print(f"{len(listed)} open incident{'' if len(listed) == 1 else 's'} · {dated(data)}")
    elif found.get("overall_status") == "holding":
        print("No open incident · " + dated(data))
    else:
        print(f"No incident listed, and the server's state is {words(found.get('overall_status'))} · {dated(data)}")
    for row in listed:
        print(f"  {clean(row.get('id'), 40)}  {words(row.get('severity'))}  {clean(row.get('title'))}")
        print(f"      evidence {words(row.get('evidence'))}, last observed {clean(row.get('last_observed_at'), 40)}")
    if gaps:
        unread = len(launcher.open_failures(data)) if type(data.get("failures")) is list else 0
        if unread and unread < gaps:
            other = gaps - unread
            print(f"{gaps} diagnosis coverage gap{'' if gaps == 1 else 's'} "
                  f"({unread} snapshot check{'' if unread == 1 else 's'} not read, "
                  f"plus {other} check{'' if other == 1 else 's'} not set up or stale), so there can be more.")
        elif unread:
            print(f"{gaps} snapshot check{'' if gaps == 1 else 's'} not read, so there can be more.")
        else:
            print(f"{gaps} diagnosis check{'' if gaps == 1 else 's'} not set up or gave no evidence, so there can be more.")
    if listed:
        print(f"Open one: {LAUNCHER} --call incident_get --arg id=<id>")
    return 0


def site_fact(row, key, word, *times):
    """One fact of a site with its own time, or None when no saved record covers it."""
    if row.get(key) is None:
        return None
    fact = launcher.section(row[key])
    at = next((f", {said} {clean(fact[name], 40)}" for name, said in times if fact.get(name)), "")
    return f"{word} {words(fact.get('state'))}{at}"


# Where a site that a Club server keeps is now (internal/facts/club_care.go).
PUBLICATION = {"not-published": "not published yet", "published-http": "published, HTTPS not on yet",
               "published-https": "published with HTTPS", "withdrawn": "taken off its public name"}


def configured_app_label(site):
    """Short plain-text description of one site found in web server config."""
    if site.get("access") == "not-readable":
        return "found, not readable by this account"
    if site.get("kind") == "wordpress":
        return "WordPress"
    if site.get("framework") == "laravel":
        version = clean(site.get("framework_version"), 40) if site.get("framework_version") else ""
        return f"Laravel {version}".strip()
    return clean(site.get("kind"), 40)


def sites():
    # The sites are joined from several saved records, so an unreadable snapshot
    # fails the tool and can still leave them in the answer.
    data, failed = call("site_list", {"limit": 100})
    if failed and "sites" not in data:
        raise Fault("site_list could not answer: " + clean(data.get("message"), 400))
    listed, page = rows(data["sites"]), launcher.section(data["page"])
    registration = launcher.section(data["registration"])
    configured = data.get("configured_sites")
    configured_list = rows(configured["sites"]) if type(configured) is dict and type(configured.get("sites")) is list else []
    when = "the server snapshot could not be read" if failed else dated(data)
    if listed:
        print(f"{len(listed)} site{'' if len(listed) == 1 else 's'} · {when}")
    elif configured_list:
        print(f"No site in Siteworthy's care · {when}")
        print("Found in web server config (not in Siteworthy care):")
        for site in configured_list:
            name = clean(site.get("untrusted_name")) if site.get("untrusted_name") else "name not known"
            print(f"  {name}  {configured_app_label(site)}")
        total = configured.get("total_observed")
        if type(total) is int and total > len(configured_list):
            print(f"  and {launcher.count(total - len(configured_list), 10 ** 6)} more in web server config")
        omitted = configured.get("collector_omitted")
        if type(omitted) is int and omitted > 0:
            print(f"  {launcher.count(omitted, 10 ** 6)} more left out by the collector")
        unreadable = configured.get("unreadable_folders")
        if type(unreadable) is int and unreadable > 0:
            count_unreadable = launcher.count(unreadable, 10 ** 6)
            print(f"  {count_unreadable} site folder{'' if count_unreadable == 1 else 's'} could not be read")
    else:
        print(f"No site in the saved records. That does not prove that the server has none · {when}")
    for row in listed:
        # A site that a Club server took off its public name and never backed up is not in care.
        care = {"registration", "care-declaration", "selected-site"} & set(row["declared_by"]) or (
            "club-care" in row["declared_by"] and "care" in row)
        names = [clean(name) for name in (row.get("untrusted_label"), *(row.get("untrusted_domains") or [])[:3]) if name]
        print("  " + "  ".join([clean(row.get("untrusted_site_ref")), *names,
                                "in Siteworthy care" if care else "not declared in Siteworthy care",
                                *([PUBLICATION.get(row["publication"], "publication not known")] if "publication" in row else [])]))
        facts = [fact for fact in (
            site_fact(row, "backup", "backup", ("newest_at", "newest")),
            site_fact(row, "restore", "restore", ("last_proven_at", "last proven"), ("last_reported_at", "last reported"))) if fact]
        if facts:
            print("      " + "; ".join(facts))
        flagged, unknown = (", ".join(words(word).replace("_", " ") for word in row[key]) for key in ("attention", "not_observed"))
        print("      needs attention: " + (flagged or "nothing in what was observed"))
        if unknown:
            print("      not known: " + unknown)
        unread = row.get("records_unreadable")
        if unread:
            print("      records on the server that could not be read: " + ", ".join(map(words, unread)))
    more = page.get("remaining")
    if more:
        print(f"{launcher.count(more, 10 ** 6)} more. Next page, as JSON: {LAUNCHER} --call site_list --arg "
              + shlex.quote("cursor=" + clean(page.get("next_cursor"))))
    if page.get("rows_too_large"):
        print("Some sites are too large to list.")
    if registration.get("complete") is not True:
        print(f"This reader has no full list of registered sites ({words(registration.get('reason'))}), so a site can be missing.")
    if data.get("site_identities") == "unreadable":
        print("The file that joins a site's names was refused, so one site can show as two.")
    unplaced = data.get("incidents_without_site")
    if unplaced:
        print(f"{launcher.count(unplaced, 10 ** 6)} open incident{' names' if unplaced == 1 else 's name'} no site: {LAUNCHER} incidents")
    return 0


NOT_LISTED = {
    "selected-log-empty": "The receipt log is empty.",
    "selected-log-busy": "The receipt log is being written. Try again in a minute.",
    "native-cycle-selection": "This server records care as native cycles, not in a receipt log.",
}


def receipt_entries():
    """(entries newest first, how many older ones are not listed, why none are listed or None)."""
    # The log is read apart from the snapshot: an unreadable snapshot fails the
    # tool and can still leave the receipts in the answer.
    data, failed = call("selected_operation")
    log = data.get("receipt_entries")
    if log is None:
        if failed:
            raise Fault("selected_operation could not answer: " + clean(data.get("message"), 400), lost=True)
        return [], 0, "not-selected", data
    log = launcher.section(log)
    if log["available"] is not True:
        return [], 0, launcher.text(log["reason"]), data
    return rows(log["entries"]), launcher.count(log["entries_omitted"], 10 ** 12), None, data


def entry_line(entry):
    kind = entry.get("check_kind") or entry.get("kind")
    outcome = entry.get("recorded_outcome")
    return "  ".join(part for part in (
        clean(entry.get("recorded_completed_at"), 40) if entry.get("recorded_completed_at") else "time not recorded",
        clean(kind, 40), clean(outcome, 20) if outcome else "outcome not recorded",
        clean(entry["recorded_site"], 40) if entry.get("recorded_site") else "",
        "receipt " + clean(entry.get("receipt_id"), 12).rstrip("…")) if part)


def receipts():
    entries, omitted, reason, data = receipt_entries()
    if reason:
        print("No receipts to list. " + NOT_LISTED.get(
            reason, "This reader has no receipt log selected." if reason == "not-selected"
            else f"The receipt log did not verify ({words(reason)})."))
        if reason == "native-cycle-selection":
            print(f"See them with {LAUNCHER} --call care_status")
        return 0 if reason in (*NOT_LISTED, "not-selected") else 1
    print(f"{len(entries)} newest receipt{'' if len(entries) == 1 else 's'}, newest first · the whole log verified")
    for entry in entries:
        print("  " + entry_line(entry))
    if omitted:
        print(f"{omitted} older receipt{' is' if omitted == 1 else 's are'} not listed.")
    return 0


# --- Waiting ---------------------------------------------------------------------

def native_receipts(data):
    """Receipt ids of a native-cycle care selection."""
    source = data.get("care_source")
    if type(source) is not dict and type(data.get("care_expectations")) is dict:
        source = data["care_expectations"].get("source")
    if type(source) is not dict or source.get("availability") != "verified":
        return []
    return [reference.get("receipt_id") for reference in rows(source.get("references") or [])]


def matches(entry, target):
    if target in CHECKS:
        return target in (entry.get("check_kind"), entry.get("kind"))
    return type(entry.get("receipt_id")) is str and entry["receipt_id"].startswith(target)


def recent(entry, since):
    done = entry.get("recorded_completed_at")
    return since is not None and type(done) is str and done.endswith("Z") and done[:19] >= since


def look(target, after, since=None):
    """(the found receipt's line or None, the newest matching sequence at this read).

    after is None until a read lists the log. since is then the oldest completion
    time that still counts as new, when an earlier read of this wait listed nothing.
    """
    entries, _, reason, data = receipt_entries()
    if reason == "native-cycle-selection":
        if target in CHECKS:
            raise Fault("this server records care as native cycles, so wait for a receipt id, not a check's name", 2)
        found = [i for i in native_receipts(data) if type(i) is str and i.startswith(target)]
        return ("receipt " + clean(found[0], 64) if found else None), after
    if reason == "not-selected":
        raise Fault("this reader has no receipt log, so no receipt can appear here")
    found = [entry for entry in entries if matches(entry, target)]
    newest = launcher.count(found[0]["receipt_sequence"], 10 ** 15) if found else 0
    if found and (target not in CHECKS or (newest > after if after is not None else recent(found[0], since))):
        return entry_line(found[0]), newest
    # Before the first full read there is no "newest so far" to compare with.
    return None, after if reason not in (None, "selected-log-empty") else newest if after is None else after


def wait(args, clock=time.monotonic, sleep=time.sleep, now=time.time):
    minutes = WAIT_MINUTES
    if len(args) == 3 and args[1] == "--for" and re.fullmatch(r"[1-9][0-9]{0,2}", args[2]):
        minutes = int(args[2])
        args = args[:1]
    if len(args) != 1 or minutes > MAX_WAIT_MINUTES or not (args[0] in CHECKS or RECEIPT.fullmatch(args[0])):
        raise Fault("--wait takes a receipt id (12 to 64 hex characters) or one of " + ", ".join(CHECKS)
                    + f", then an optional --for <1 to {MAX_WAIT_MINUTES} minutes>", 2)
    target, end = args[0], clock() + minutes * 60
    began = time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(now() - RECORDING_SECONDS))
    after, since = None, None
    while True:
        missed = None
        try:
            found, after = look(target, after, since)
        except Fault as fault:
            if not fault.lost:
                raise
            found, missed = None, fault  # one lost read does not end the wait
        if found is not None:
            break
        if since is None:
            since = began
            print("siteworthy-mcp: " + (f"the first read failed: {missed}\nsiteworthy-mcp: " if missed else "")
                  + f"waiting up to {minutes} min for "
                  + (f"a new {target} receipt" if target in CHECKS else f"receipt {target[:12]}")
                  + ", one read a minute", file=sys.stderr, flush=True)
        left = end - clock()
        if left <= 0:
            print(f"No receipt after {minutes} min. That does not prove that nothing ran."
                  + (f" The last read failed: {missed}" if missed else ""))
            return 3
        sleep(min(POLL_SECONDS, left))
    print("Recorded: " + found)
    return 0


def main(args):
    verb, rest = args[0], args[1:]
    try:
        if verb == "--call":
            return call_read(rest)
        if verb == "--wait":
            return wait(rest)
        if rest:
            raise Fault("unsupported launcher arguments", 2)
        return {"--reader-tools": reader_tools, "incidents": incidents, "sites": sites, "receipts": receipts}[verb]()
    except Fault as fault:
        print("siteworthy-mcp: " + str(fault), file=sys.stderr)
        return fault.status
    except (KeyError, TypeError, ValueError):
        print("siteworthy-mcp: the reader's answer has a shape this plugin does not know. Update the plugin",
              file=sys.stderr)
        return 1


if __name__ == "__main__":
    try:
        status = main(sys.argv[1:])
        sys.stdout.flush()
    except (BrokenPipeError, KeyboardInterrupt):
        with open(os.devnull, "w") as sink:
            os.dup2(sink.fileno(), sys.stdout.fileno())
        sys.exit(2)
    sys.exit(status)
