"""What the server's gate allows, its record, and one change at a time from the chat.

A local MCP server on the person's own computer, apart from the reader. The
reader (`siteworthy mcp`) cannot change anything. Here:

  change_options   the pinned policy's changes, and what is possible now
  change_history   the gate's chain, checked against the head kept here
  change_send      one change, after the person's yes and their approval key

The model names a change and a site, and nothing else. This file fills in the
request from the server's records (first_site.py). The yes comes from a form
that the client shows to the person (MCP elicitation), so the model cannot give
it. Then ssh-keygen and ssh take the key's passphrase, PIN or touch in a window
of their own: it never passes through this process. A client without forms, a
computer without such a window, and a key that would ask for nothing all get the
command for the person's own terminal. See docs/club-changes.md.
"""
import contextlib
import json
import os
import queue
import shlex
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import gate  # noqa: E402

PROTOCOL = gate.summary.PROTOCOL
YES_SECONDS = 600       # a form without an answer sends nothing
ANSWER_SECONDS = 45     # a longer change goes on; the client gets an answer now
ROWS, ROWS_MAX = 20, 100
READS = (gate.EXPORT, "care-records")
TERMINAL = f"sh {shlex.quote(str(Path(__file__).resolve().parents[1] / 'scripts' / 'siteworthy-gate'))} care"
WINDOW_SECONDS = 240    # each of the two key windows; both end inside the request's 10 minutes
OUTPUT_FILE = "last-change-output"  # what the command printed, for the person

SITE = {"type": "string", "pattern": "^[a-z0-9]([a-z0-9-]{0,38}[a-z0-9])?$", "description": "The site's short name on the server."}


def tool(name, title, description, properties, required=(), read=True):
    return {"name": name, "title": title, "description": description,
            "inputSchema": {"type": "object", "properties": properties, "required": list(required), "additionalProperties": False},
            "annotations": {"readOnlyHint": read, "destructiveHint": not read, "idempotentHint": read, "openWorldHint": False}}


TOOLS = [
    tool("change_options", "What can we safely do next",
         "Use this when the person asks what can safely be done next on their Club server. Lists the changes the server's "
         "own policy allows, what each touches, when it stops and the way back, and which are possible now for each site. "
         "With site, gives the reason for every change that is not possible. Changes nothing.", {"site": SITE}),
    tool("change_history", "What the gate did",
         "Use this when the person asks what was changed, refused or approved on their Club server. Gives the gate's own "
         "record, newest first, after a check against the head kept on this computer. Changes nothing.",
         {"limit": {"type": "integer", "minimum": 1, "maximum": ROWS_MAX, "description": f"Rows to give (default {ROWS})."},
          "reads": {"type": "boolean", "description": "Also give the reads of the record itself (default false)."}}),
    tool("change_send", "Ask to send one change",
         "Use this only when the person asks for one change from change_options. Shows them the whole request in a form. "
         "Only their yes there and their own approval key send it. Never ask for a key, PIN or passphrase in chat.",
         {"change": {"type": "string", "pattern": "^[a-z][a-z0-9-]{0,62}$", "description": "A name from change_options."},
          "site": SITE}, ("change", "site"), read=False),
]


# --- Reads ---------------------------------------------------------------------

def records_of(care):
    values = gate.gate_values()
    records = care.read_records(gate, values)
    if not isinstance(records.get("gate"), dict):
        raise gate.Failed("the server's Siteworthy is older than this plugin and does not list its changes; update the server first")
    return values, records


def for_a_site(change):
    """A change of the whole server names no site: the console's buttons ask for those (actions.py)."""
    return "site" in change.get("fields", ["site"])


def allowed(records):
    """Why no change is possible at all, or None."""
    reason = records["gate"].get("reason")
    if reason:
        return {"policy-expired": "The server's policy has ended. Run the install command again to renew it.",
                "policy-pin-mismatch": "The server's policy is not the one the gate was installed with. The gate refuses every change.",
                "policy-pin-unknown": "The server does not show which policy its gate accepts. Run the install command again.",
                "stopped": "The gate's off switch is set on the server. A person must find out why before they remove it.",
                }.get(reason, f"The gate would refuse every change now ({gate.plain(reason)}).")
    if not records["gate"]["changes"]:
        return "No approval key is enrolled on this server, so it takes no changes."
    return None


def next_text(care, facts, records, values, blocked):
    """What `siteworthy-gate care` would do next for the site: the one to suggest first."""
    if blocked or facts is None:
        return blocked or care.ELSEWHERE
    try:
        step = care.next_step(facts, records, values["host"])
    except (gate.Failed, gate.summary.Refused) as problem:
        return str(problem)
    return f"{step.name}: {step.text}" if step.kind == "run" else step.text


def options(site=None):
    care = gate.first_site()
    values, records = records_of(care)
    changes, blocked = [c for c in records["gate"]["changes"] if for_a_site(c)], allowed(records)
    known = [s["site"] for s in records["sites"] if gate.re.fullmatch(SITE["pattern"].strip("^$"), s["site"])]
    names = [site] if site else sorted(known)
    sites = []
    for name in names:
        facts = care.load_facts(gate, name, values)
        if site and facts is None and not any(s["site"] == name for s in records["sites"]):
            raise gate.Failed(f"no site named {name} is on the server or was started on this computer")
        rows = []
        for change in changes:
            try:
                offer = blocked or care.offer(change["name"], name, facts, records, values["host"])
            except (gate.Failed, gate.summary.Refused) as problem:  # one site's files must not hide the others
                offer = str(problem)
            rows.append({"change": change["name"], "possible": not isinstance(offer, str),
                         "untrusted_why": offer if isinstance(offer, str) else offer.text})
        row = {"site": name, "possible": [r["change"] for r in rows if r["possible"]],
               "untrusted_next": next_text(care, facts, records, values, blocked)}
        if site:
            row["changes"] = rows
        sites.append(row)
    return {"server": values["host"], "read_at": records["at"], "policy_ends": records["gate"]["expires_at"] or None,
            "blocked": blocked, "untrusted_changes": changes, "sites": sites,
            "sites_with_a_name_that_is_not_valid": len(records["sites"]) - len(known),
            "not_checked": ["Open incidents. Read them with incident_list before you suggest a change."],
            "rules": ["Every other change is refused by the gate.",
                      f"A new site starts in the person's own terminal: {TERMINAL} <site> --export <private directory> --url https://<host>",
                      "change_send asks the person first. Their approval key signs each change."]}


def history(limit=ROWS, reads=False):
    values = gate.gate_values()
    _, records, warning = gate.custody(values)
    rows, started = [], {}
    for r in records:
        row = {"record": r["seq"], "change": gate.plain(r["name"]) or "not a permitted name", "at": r["at"],
               "request_sha256": r["request_sha256"], "policy_sha256": r["policy_sha256"]}
        key = (r["name"], r["request_sha256"])
        if r["phase"] == "started":
            rows.append(dict(row, outcome="started; no end is recorded"))
            started[key] = rows[-1]
        elif r["phase"] == "finished" and key in started:
            outcome = "completed" if r["exit_code"] == 0 else "failed"
            if r["exit_code"] < 0:
                outcome = "timed out" if r["reason"] == "timeout" else "was stopped"
            started.pop(key).update(outcome=outcome, exit_code=r["exit_code"], seconds=round(r["duration_ms"] / 1000, 1),
                                    finished_at=r["at"], receipt=r["seq"])
        else:
            rows.append(dict(row, outcome=r["phase"] if r["phase"] in ("refused", "finished") else "unknown",
                             reason=gate.plain(str(r["reason"]))[:64]))
    if not reads:
        rows = [row for row in rows if row["change"] not in READS]
    return {"server": values["host"], "checked": warning is None, "warning": warning, "records": len(records),
            "changes": len(rows), "rows": rows[::-1][:limit],
            "not_here": "A revoked or unknown key is refused by SSH before the gate, so it leaves no row here."}


# --- The person's key ------------------------------------------------------------

# Each asks in a window of its own and gives the answer to ssh, not to us. A
# window without an answer closes by itself, so a hidden one cannot hold the change.
MAC_WINDOW = rf"""#!/bin/sh
title='Siteworthy: your approval key'
case ${{SSH_ASKPASS_PROMPT:-}} in
none) exec /usr/bin/osascript -e 'on run a' -e 'display dialog (item 1 of a) with title (item 2 of a) buttons {{"OK"}} default button 1 giving up after {WINDOW_SECONDS}' -e 'end run' "$1" "$title" >/dev/null ;;
confirm) exit 1 ;;
esac
exec /usr/bin/osascript -e 'on run a' -e 'set r to display dialog (item 1 of a) with title (item 2 of a) default answer "" with hidden answer giving up after {WINDOW_SECONDS}' -e 'if gave up of r then error number -128' -e 'text returned of r' -e 'end run' "$1" "$title"
"""
# Not ksshaskpass: it can keep a passphrase and then answer with no window.
LINUX_WINDOWS = ("/usr/bin/ssh-askpass", "/usr/bin/lxqt-openssh-askpass",
                 "/usr/lib/ssh/x11-ssh-askpass", "/usr/lib/openssh/gnome-ssh-askpass",
                 "/usr/libexec/openssh/gnome-ssh-askpass")


# /usr/bin/ssh-askpass is often a link, so the program it leads to must be one of these.
ASKS_EACH_TIME = ("ssh-askpass", "x11-ssh-askpass", "lxqt-openssh-askpass", "gnome-ssh-askpass", "gnome-ssh-askpass2",
                  "gnome-ssh-askpass3")


@contextlib.contextmanager
def key_window():
    """The subprocess settings that make ssh-keygen and ssh ask in a window."""
    with tempfile.TemporaryDirectory(prefix="siteworthy-ask-") as folder:
        script = MAC_WINDOW
        touch = gate.read_private(gate.TOUCH_FILE)
        if touch is not None and takes_passphrase():  # the passphrase is in 1Password (touch_id.py)
            reference, account = (touch.decode("utf-8", errors="replace").split("\n") + [""])[:2]
            script = "#!/bin/sh\nexec " + shlex.join([
                sys.executable, "-I", "-B", str(Path(__file__).resolve().with_name("touch_id.py")), reference, account,
                str(gate.home() / gate.APPROVAL_KEY)]) + ' "$1"\n'
        elif sys.platform != "darwin":
            shown = os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")
            found = [os.path.realpath(p) for p in LINUX_WINDOWS if shown and os.access(p, os.X_OK)]
            program = next((p for p in found if os.path.basename(p) in ASKS_EACH_TIME), None)
            if program is None:
                raise gate.Failed("this computer has no window that can ask for your key")
            script = f'#!/bin/sh\nexec timeout {WINDOW_SECONDS} {shlex.quote(program)} "$1"\n'
        program = os.path.join(folder, "ask")
        with open(os.open(program, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o700), "w") as out:
            out.write(script)
        environment = dict(os.environ, SSH_ASKPASS=program, SSH_ASKPASS_REQUIRE="force")
        environment.setdefault("DISPLAY", ":0")  # an older ssh asks in a window only with this set
        yield {"env": environment, "start_new_session": True}  # no terminal to fall back to


def takes_passphrase():
    """False for a hardware key, which asks for its PIN: 1Password has no answer to that. Also when nobody can tell."""
    try:
        shown = subprocess.run([gate.KEYGEN, "-l", "-f", str(gate.home() / gate.APPROVAL_KEY)], stdin=subprocess.DEVNULL,
                               stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=20)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return shown.returncode == 0 and not shown.stdout.rstrip().endswith(b"-SK)")


def key_asks():
    """Refuse a key that signs without asking its owner: then only a terminal's yes stands before it."""
    key = gate.home() / gate.APPROVAL_KEY
    if not os.path.lexists(key):
        raise gate.Failed("this computer has no approval key")
    try:
        opened = subprocess.run([gate.KEYGEN, "-y", "-P", "", "-f", str(key)], stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=20)
    except (OSError, subprocess.TimeoutExpired):
        raise gate.Failed("cannot start ssh-keygen") from None
    if opened.returncode == 0 and not opened.stdout.startswith(b"sk-"):
        raise gate.Failed("your approval key has no passphrase, so nothing would ask you. Add one with "
                          f"`ssh-keygen -p -f {shlex.quote(str(key))}`")


# --- The server --------------------------------------------------------------------

class Server:
    """One loop reads the client's messages and the running change's events."""

    def __init__(self, out):
        self.out, self.inbox = out, queue.Queue()
        self.forms = False
        self.app = {}      # what the client calls itself: a label for the record, never a permission
        self.job = None    # the one change that waits for the person or runs
        self.worker = None  # the last change's thread; after a no it may still read the record
        self.last = None   # the result of a change whose call was already answered

    def write(self, message):
        self.out.write(json.dumps(dict({"jsonrpc": "2.0"}, **message)) + "\n")
        self.out.flush()

    def reply(self, ident, value, error=False):
        if ident is not None:
            self.write({"id": ident, "result": {"content": [{"type": "text", "text": json.dumps(value)}],
                                                "structuredContent": value, "isError": error}})

    def read(self, source):
        for line in source:
            try:
                message = json.loads(line)
            except ValueError:
                continue
            if isinstance(message, dict):
                self.inbox.put(("message", message))
        self.inbox.put(("closed", None))

    def serve(self, source):
        threading.Thread(target=self.read, args=(source,), daemon=True).start()
        while True:
            job = self.job
            try:
                kind, value = self.inbox.get(timeout=max(0, job["until"] - time.monotonic()) if job and job["until"] else None)
            except queue.Empty:
                self.late(job)
                continue
            if kind == "closed":
                if job:
                    job["answer"].put(False)
                return 0
            if kind == "message":
                self.message(value)
            elif value[0] is job:  # not from a change that the person already declined
                (self.ask if kind == "ask" else self.done)(*value)

    def message(self, m):
        method, ident = m.get("method"), m.get("id")
        params = m.get("params") if isinstance(m.get("params"), dict) else {}
        if method is None:
            if self.job and self.job["form"] is not None and ident == self.job["form"]:
                result = m.get("result") if isinstance(m.get("result"), dict) else {}
                content = result.get("content") if isinstance(result.get("content"), dict) else {}
                self.answered(result.get("action") == "accept" and content.get("send") is True)
        elif method == "initialize":
            client = params.get("capabilities") if isinstance(params.get("capabilities"), dict) else {}
            # An empty elicitation object means forms; a client with links only names just those.
            forms = client.get("elicitation")
            self.forms = isinstance(forms, dict) and (not forms or "form" in forms)
            info = params.get("clientInfo") if isinstance(params.get("clientInfo"), dict) else {}
            self.app = gate.app_label({k: info[k] for k in ("name", "version") if k in info}) or {}
            self.write({"id": ident, "result": {
                "protocolVersion": PROTOCOL, "capabilities": {"tools": {}},
                "serverInfo": {"name": "siteworthy-changes", "version": gate.summary.plugin_version() or "0"},
                "instructions": "Changes on the person's own Club server. Only the person can approve one."}})
        elif method == "ping":
            self.write({"id": ident, "result": {}})
        elif method == "tools/list":
            self.write({"id": ident, "result": {"tools": TOOLS if connected() else []}})
        elif method == "tools/call":
            self.call(ident, params.get("name"), params.get("arguments") or {})
        elif method == "notifications/cancelled":
            job = self.job
            if job and not job["sent"] and job["call"] is not None and params.get("requestId") == job["call"]:
                job["call"] = None
                if job["form"] is not None:
                    self.write({"method": "notifications/cancelled", "params": {"requestId": job["form"], "reason": "cancelled"}})
                self.answered(False)
        elif ident is not None:
            self.write({"id": ident, "error": {"code": -32601, "message": "method not found"}})

    def call(self, ident, name, arguments):
        known = next((t for t in TOOLS if t["name"] == name), None)
        try:
            check(known, arguments)
            if self.job and self.job["sent"] and name == "change_history":  # the gate is busy until it ends
                self.reply(ident, {"state": "waits for the key or runs", "change": self.job["change"], "site": self.job["site"],
                                   "next": "Ask again later for its result. Do not send it again."})
                return
            if self.job:
                raise gate.Failed(f"`{self.job['change']}` for {self.job['site']} " + (
                    "was approved and still runs" if self.job["sent"] else "waits for the person's answer")
                    + "; ask again when it ends")
            if self.worker:
                self.worker.join(5)  # two readers would write the kept head at once
                if self.worker.is_alive():
                    raise gate.Failed("the last change's check still ends; ask again in a moment")
            if name == "change_options":
                self.reply(ident, options(**arguments))
            elif name == "change_history":
                value, self.last = dict(history(**arguments), last_sent=self.last), None
                self.reply(ident, value, error=not value["checked"])
            else:
                self.send(ident, **arguments)
        except Exception as problem:  # noqa: BLE001 - every problem is an answer; the text is ours
            self.reply(ident, {"error": explain(problem)}, error=True)

    # --- One change ---

    def send(self, ident, change, site):
        care = gate.first_site()
        values, records = records_of(care)
        blocked = allowed(records)
        if blocked:
            raise gate.Failed(blocked)
        if change not in [c["name"] for c in records["gate"]["changes"] if for_a_site(c)]:
            raise gate.Failed(f"the server's policy has no change named {change}; nothing was sent")
        facts = care.load_facts(gate, site, values)
        step = care.offer(change, site, facts, records, values["host"])
        if isinstance(step, str):
            raise gate.Failed(f"`{change}` is not possible for {site} now. {step}")
        own = (f"The person can approve it in their own terminal: {TERMINAL} {site}" if facts else
               "Use a client that can show the person a form")
        if not self.forms:
            raise gate.Failed(f"this client cannot show the person a form, so nothing was sent. {own}")
        try:
            key_asks()
            with key_window():
                pass
        except gate.Failed as problem:
            raise gate.Failed(f"{problem}. Nothing was sent. {own}") from None
        fact = next(c for c in records["gate"]["changes"] if c["name"] == change)
        self.job = {"call": ident, "change": change, "site": site, "form": None, "until": None, "answer": queue.Queue(),
                    "sent": False, "intro": [step.text, "", *(f"{label}: {gate.plain(str(fact[key]))}" for label, key in (
                        ("Touches", "touches"), ("Stops when", "stops"), ("Way back", "way_back")))]}
        self.worker = threading.Thread(target=self.work, args=(self.job, care, facts, step, values["host"]), daemon=True)
        self.worker.start()

    def work(self, job, care, facts, step, host):
        """Runs in its own thread: it only talks to the loop."""
        lines = []

        def yes(name, host):
            self.inbox.put(("ask", (job, list(lines))))
            return job["answer"].get()

        try:
            with key_window() as child:
                code = care.send(gate, facts, step, yes=yes, say=lines.append, child=child, strict=True,
                                 drafter=self.app, at=host)
        except gate.NotSent as problem:
            job["sent"], code = False, 3
            lines.append(str(problem))
        except Exception as problem:  # noqa: BLE001
            code, lines = 1, lines + [explain(problem)]
        self.inbox.put(("done", (job, code, lines)))

    def ask(self, job, lines):
        job["form"], job["until"] = "yes-" + os.urandom(8).hex(), time.monotonic() + YES_SECONDS
        text = "\n".join([*job["intro"], "", *lines, "", "After your yes, your approval key asks you in its own window. "
                          "Never type its PIN or passphrase in the chat."])
        self.write({"id": job["form"], "method": "elicitation/create", "params": {
            "message": text, "requestedSchema": {"type": "object", "required": ["send"], "properties": {"send": {
                "type": "boolean", "title": f"Send `{job['change']}` for {job['site']}", "default": False}}}}})

    def answered(self, yes):
        job = self.job
        job["form"], job["sent"] = None, yes
        job["until"] = time.monotonic() + ANSWER_SECONDS
        job["answer"].put(yes)
        if not yes:
            self.done(job, 3, ["Cancelled. Nothing was sent."])

    def late(self, job):
        if job["form"] is not None:
            self.write({"method": "notifications/cancelled", "params": {"requestId": job["form"], "reason": "no answer"}})
            self.answered(False)
            return
        self.reply(job["call"], {"state": "sent or signing", "change": job["change"], "site": job["site"],
                                 "next": "The person said yes. It goes on without the chat. Read change_history later. "
                                         "Do not send it again."})
        job["call"], job["until"] = None, None

    def done(self, job, code, lines):
        """The model gets our own last line: the receipt, or why there is none. What the
        command printed can name paths and addresses, so it goes to a file for the person."""
        ours = [line for line in lines if not line.startswith("  | ")]
        output = "".join(line[4:] + "\n" for line in lines if line.startswith("  | "))
        result = {"state": "completed" if code == 0 else "not sent" if not job["sent"] else
                  "refused or failed" if code == 3 else "uncertain", "change": job["change"], "site": job["site"], "message": ours[-1] if ours else ""}
        if output:
            result["output"] = f"The command's own output is only for the person, in ~/.config/siteworthy/{OUTPUT_FILE}."
            try:
                gate.write_private(OUTPUT_FILE, output.encode())
            except (gate.summary.Refused, gate.Failed, OSError):
                result["output"] = "The command's own output could not be kept on this computer."
        if job["call"] is not None:
            self.reply(job["call"], result, error=code != 0)
        else:
            self.last = result
        self.job = None


def check(known, arguments):
    """The arguments against the tool's own schema."""
    if known is None:
        raise gate.Failed("no such tool")
    schema = known["inputSchema"]
    if not isinstance(arguments, dict) or set(arguments) - set(schema["properties"]) or set(schema["required"]) - set(arguments):
        raise gate.Failed("wrong arguments for " + known["name"])
    for name, value in arguments.items():
        rule = schema["properties"][name]
        if rule["type"] == "string":
            good = isinstance(value, str) and gate.re.fullmatch(rule["pattern"].strip("^$"), value)
        elif rule["type"] == "integer":
            good = type(value) is int and rule["minimum"] <= value <= rule["maximum"]
        else:
            good = isinstance(value, bool)
        if not good:
            raise gate.Failed(f"{name} is not valid")


def connected():
    try:
        return bool(gate.places())
    except (gate.summary.Refused, OSError):
        return False


def explain(problem):
    if isinstance(problem, (gate.Failed, gate.summary.Refused)):
        return str(problem)
    if isinstance(problem, gate.Broken):
        return (f"the gate's record is not a valid chain ({problem}). Do not trust changes made through it. Ask in the "
                "members' channel.")
    return "the change tools stopped on this computer (" + type(problem).__name__ + "). Read change_history before you try again"


if __name__ == "__main__":
    sys.exit(Server(sys.stdout).serve(sys.stdin))
