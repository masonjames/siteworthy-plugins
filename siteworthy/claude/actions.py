"""What the console's buttons can do: a plan, the person's approval, and how it ended.

  action_plan     reads the exact change from the server; changes nothing
  action_start    opens a window on the person's own computer; approves nothing
  action_status   where it is, and the result

Only the person approves: a yes in the window, then their approval key. A page or a
model can ask for the window and no more. The window's text comes from the server's own
plan, never from the caller. The change runs in a process of its own (`run`), so it goes
on when the chat closes. See docs/console-actions.md.
"""
import contextlib
import fcntl
import json
import os
import re
import shlex
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import changes  # noqa: E402

gate = changes.gate
PLAN, UPDATE = "server-packages-plan", "server-packages-update"
FOLDER = "actions"
VERSION = "siteworthy-action-v1"
PLAN_MINUTES = 15
KEEP_DAYS = 30
MOST = 25            # the window has to show every one of them
WINDOW_SECONDS = 600
OPEN = ("waiting-for-you", "running")
PLAN_ID = re.compile(r"act_[0-9a-f]{32}")
NAME = re.compile(r"[a-z0-9][a-z0-9+.-]{0,127}")
ARCHITECTURE = re.compile(r"[a-z0-9][a-z0-9-]{0,31}")
PACKAGE_VERSION = re.compile(r"[A-Za-z0-9][A-Za-z0-9.+~:-]{0,127}")
SERVICE = re.compile(r"[A-Za-z0-9][A-Za-z0-9@._:-]{0,127}")
ZENITY = "/usr/bin/zenity"
OSASCRIPT = "/usr/bin/osascript"
TERMINAL = f"sh {shlex.quote(str(Path(__file__).resolve().parents[1] / 'bin' / 'siteworthy-gate'))} approve"

PACKAGE = {"type": "object", "additionalProperties": False, "required": ["name", "architecture", "from", "to"],
           "properties": {"name": {"type": "string"}, "architecture": {"type": "string"},
                          "from": {"type": "string"}, "to": {"type": "string"}}}
ID = {"type": "object", "additionalProperties": False, "required": ["plan_id"],
      "properties": {"plan_id": {"type": "string", "pattern": "^act_[0-9a-f]{32}$"}}}


def tool(name, title, description, schema, read=True):
    return {"name": name, "title": title, "description": description, "inputSchema": schema,
            "annotations": {"readOnlyHint": read, "destructiveHint": not read, "idempotentHint": read,
                            "openWorldHint": False},
            "_meta": {"securitySchemes": [{"type": "noauth"}]}}


TOOLS = [
    tool("action_plan", "Plan server updates",
         "Use this when the person wants to install Ubuntu updates now. Reads the exact change from this server and "
         "whether it is possible. Give packages, or security: true for all security updates. Changes nothing.",
         {"type": "object", "additionalProperties": False, "required": ["kind", "target"], "properties": {
             "kind": {"type": "string", "enum": ["update-packages"]},
             "target": {"type": "object", "additionalProperties": False, "properties": {
                 "security": {"type": "boolean"},
                 "packages": {"type": "array", "minItems": 1, "maxItems": MOST, "items": PACKAGE}}}}}),
    tool("action_start", "Ask for approval",
         "Use this only when the person asks to go on with a plan from action_plan. Opens a window on their computer "
         "that shows the change. Only their yes there and their own key send it. Never ask for a key in chat.",
         ID, read=False),
    tool("action_status", "How it went",
         "Where a planned action is, and its result. Changes nothing.", ID),
]
NAMES = frozenset(t["name"] for t in TOOLS)

# Why a plan is not possible: (code, what the person reads, what comes next).
BLOCKED = {
    "stopped": ("stopped", "The off switch is set on this server. Find out why before you remove it.", "none"),
    "busy": ("busy", "Another update or change runs on this server now. Try again in some minutes.", "wait"),
    "packages-need-repair": ("uncertain-earlier-change", "A package on this server is half installed. A person has to "
                             "look at it before anything else is installed.", "plan-with-figaro"),
    "not-supported-here": ("not-set-up", "This server's Ubuntu version is not supported yet.", "none"),
}
LEFT_OUT = {
    "not-from-a-button": "runs your apps, a database or the connection, so plan it first",
    "not-from-ubuntu": "comes from another source than Ubuntu",
    "not-offered": "apt does not offer it now",
    "next-round": "waits for the next round, after these are installed",
}
# What the server said about an update that it did not finish.
WHY = {
    "changed": "The server has another version now than the one you approved.",
    "not-offered": "Ubuntu does not offer one of these versions any more.",
    "needs-other-packages": "The server now needs other packages too.",
    "not-from-ubuntu": "One of the files comes from another source than Ubuntu.",
    "not-from-a-button": "One of these packages has to be planned first.",
    "busy": "Another update works on the server.",
    "stopped": "The off switch was set.",
    "packages-need-repair": "A package on the server is half installed.",
    "download-failed": "The server could not download the files.",
    "interrupted": "It was stopped before it changed anything.",
}


class Not(Exception):
    """An action that is not possible now: a code, a text and what comes next."""

    def __init__(self, code, text, then="none"):
        super().__init__(text)
        self.value = {"version": "siteworthy-action-plan-v1", "possible": False, "code": code, "text": text, "next": then}


def now():
    return datetime.now(timezone.utc)


def stamp(at):
    return at.strftime("%Y-%m-%dT%H:%M:%SZ")


def count(n, one):
    return f"{n} {one}" + ("" if n == 1 else "s")


# --- Which server ------------------------------------------------------------------

def available(argv):
    """Whether this computer holds the gate of the server that the connection reads."""
    try:
        host = gate.reaches(argv)
        return host is not None and gate.gate_values(host)["host"] == host
    except (gate.Failed, gate.summary.Refused, OSError):
        return False


# --- Files on this computer ----------------------------------------------------------

def folder():
    """~/.config/siteworthy/actions, with the owner and mode that the launcher asks of the rest."""
    config = gate.summary.config_directory()
    try:
        with contextlib.suppress(FileExistsError):
            os.mkdir(FOLDER, 0o700, dir_fd=config)
        os.close(gate.summary.private_directory(FOLDER, config, FOLDER))
    finally:
        os.close(config)
    return gate.home() / ".config" / "siteworthy" / FOLDER


def save(record):
    path = folder() / (record["plan_id"] + ".json")
    fresh = path.with_suffix(f".{os.getpid()}.tmp")
    with open(os.open(fresh, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600), "w") as out:
        json.dump(record, out)
        out.flush()
        os.fsync(out.fileno())
    os.replace(fresh, path)


def load(plan_id):
    if not isinstance(plan_id, str) or not PLAN_ID.fullmatch(plan_id):
        raise gate.Failed("plan_id is not one that action_plan gave")
    try:
        with open(os.open(folder() / (plan_id + ".json"), os.O_RDONLY | os.O_NOFOLLOW)) as handle:
            record = json.load(handle)
    except (OSError, ValueError):
        raise gate.Failed("this computer has no such plan; make a new one") from None
    if not isinstance(record, dict) or record.get("version") != VERSION:
        raise gate.Failed("this plan was written by another version of the plugin; make a new one")
    return record


def forget_old():
    for path in folder().glob("act_*"):
        with contextlib.suppress(OSError):
            if path.stat().st_mtime < time.time() - KEEP_DAYS * 86400:
                path.unlink()


def take_turn():
    """The lock of the one action that may wait for the person or run, or None. The process that
    does the work holds it until it ends, however it ends."""
    fd = os.open(folder() / "lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return fd
    except OSError:
        os.close(fd)
        return None


# --- The plan ----------------------------------------------------------------------

def ask_server(values):
    """The server's own list of updates, through the gate's reader key."""
    try:
        result = subprocess.run(gate.ssh_argv(values, gate.READER_KEY, PLAN, True), stdin=subprocess.DEVNULL,
                                capture_output=True, timeout=240)
    except (OSError, subprocess.TimeoutExpired):
        raise gate.Failed("the server did not answer") from None
    if result.returncode == 255:
        raise gate.Failed("could not reach the server's gate")
    answer = gate.gate_answer(result.stderr, PLAN)
    if answer and answer[0] == "refused":
        if answer[1] in BLOCKED:
            raise Not(*BLOCKED[answer[1]])
        if answer[1] in ("command-not-named", "command-not-allowed"):
            raise Not("not-set-up", "This server's Siteworthy is older than this plugin. Update the server first.")
        raise gate.Failed(f"the gate refused the read ({answer[1]})")
    try:
        plan = json.loads(result.stdout)
    except ValueError:
        plan = None
    if result.returncode != 0 or not isinstance(plan, dict) or plan.get("version") != "server-packages-plan-v1":
        raise gate.Failed("the server did not give its list of updates")
    if plan["blocked"]:
        raise Not(*BLOCKED.get(plan["blocked"], ("not-set-up", "The server cannot install updates this way now.", "none")))
    return plan


def key_of(package):
    return f"{package['name']}:{package['architecture']}"


def sound(package):
    return (isinstance(package, dict) and all(isinstance(package.get(k), str) for k in ("name", "architecture", "from", "to"))
            and NAME.fullmatch(package["name"]) and ARCHITECTURE.fullmatch(package["architecture"])
            and PACKAGE_VERSION.fullmatch(package["from"]) and PACKAGE_VERSION.fullmatch(package["to"]))


def leave_out(offer, reason):
    return {"name": offer["name"], "reason": reason, "text": LEFT_OUT.get(reason, "cannot be installed this way")}


def together(wanted, offers):
    """These offers with the packages that each one cannot do without."""
    chosen, todo = {}, list(wanted)
    while todo:
        offer = todo.pop()
        if key_of(offer) in chosen:
            continue
        chosen[key_of(offer)] = offer
        for other in offer["with"]:
            if other not in offers or not offers[other]["possible"]:
                raise Not("not-from-a-button", f"{offer['name']} needs {gate.plain(other)}, which has to be planned first.",
                          "plan-with-figaro")
            todo.append(offers[other])
    return chosen


def choose(target, plan):
    """(the offers to install, what was left out) for the target. Raises Not."""
    offers = {key_of(o): o for o in plan["offers"] if sound(o)}
    left_out = []
    if target.get("security"):
        wanted = [o for o in offers.values() if o["security"]]
        if not wanted:
            raise Not("changed", "This server has no security updates waiting now.")
        for offer in wanted:
            if not offer["possible"]:
                left_out.append(leave_out(offer, offer["reason"]))
        wanted = [o for o in wanted if o["possible"]]
        # One that the server had no time to check can lack another package. The next plan checks it.
        ready = [o for o in wanted if not o.get("unchecked")] or wanted
        chosen = {}
        for offer in ready:
            more = {**chosen, **together([offer], offers)}
            if len(more) <= MOST:
                chosen = more
        if chosen:
            left_out += [leave_out(o, "next-round") for o in wanted if key_of(o) not in chosen]
            return [chosen[k] for k in sorted(chosen)], left_out
    else:
        wanted = []
        for package in target["packages"]:
            offer = offers.get(key_of(package))
            if offer is None or (offer["from"], offer["to"]) != (package["from"], package["to"]):
                raise Not("changed", f"{package['name']} has changed on the server since this page was read. Read it again.")
            if not offer["possible"]:
                raise Not("not-from-a-button" if offer["reason"] == "not-from-a-button" else "changed",
                          f"{offer['name']} {LEFT_OUT.get(offer['reason'], 'cannot be installed this way')}.",
                          "plan-with-figaro")
            wanted.append(offer)
    chosen = together(wanted, offers)
    if not chosen:
        raise Not("not-from-a-button", "These updates have to be planned first: "
                  + "; ".join(f"{row['name']} {row['text']}" for row in left_out) + ".", "plan-with-figaro")
    if len(chosen) > MOST:
        raise Not("not-from-a-button", f"That is {len(chosen)} packages. Choose at most {MOST} at a time, so that you can "
                  "read each one before you approve.")
    return [chosen[k] for k in sorted(chosen)], left_out


def make_plan(kind, target, server, argv):
    if kind != "update-packages":
        raise gate.Failed("this plugin has no such action yet")
    if (not isinstance(target, dict) or target.keys() - {"security", "packages"}
            or (target.get("security") is True) == ("packages" in target)):
        raise gate.Failed("target takes packages, or security: true")
    if "packages" in target and not (isinstance(target["packages"], list) and 1 <= len(target["packages"]) <= MOST
                                     and all(sound(p) and len(p) == 4 for p in target["packages"])):
        raise gate.Failed(f"packages takes 1 to {MOST} packages with name, architecture, from and to, as the server shows them")
    values = gate.gate_values(gate.reaches(argv) or "")
    plan = ask_server(values)
    offers, left_out = choose(target, plan)
    services = sorted({s for o in offers for s in o["services"] if isinstance(s, str) and SERVICE.fullmatch(s)})
    security = all(o["security"] for o in offers)
    at = now()
    record = {"version": VERSION, "plan_id": "act_" + os.urandom(16).hex(), "kind": kind, "server": server or values["host"],
              "host": values["host"], "title": f"Install {count(len(offers), 'security update' if security else 'update')} on "
                                              f"{server or values['host']}",
              "changes": [{k: o[k] for k in ("name", "architecture", "from", "to")} for o in offers],
              "security": security, "services": services, "services_read": plan["services_read"] is True,
              "unchecked": any(o.get("unchecked") is True for o in offers),
              "restart_waits": plan["restart_server"] is True, "left_out": left_out,
              "expires_at": stamp(at + timedelta(minutes=PLAN_MINUTES)), "state": "planned", "text": "",
              "started_at": None, "ended_at": None, "receipt": None, "needs_restart": None, "old_files": []}
    forget_old()
    save(record)
    return {"version": "siteworthy-action-plan-v1", "plan_id": record["plan_id"], "possible": True, "kind": kind,
            "server": record["server"], "title": record["title"], "changes": record["changes"], "left_out": left_out,
            "overrides": [], "touches": touches(record), "services": services, "way_back": "none",
            "loses": None, "backup": None, "expires_at": record["expires_at"]}


def touches(record):
    if not record["services_read"]:
        return "The server did not say which services can restart."
    if not record["services"]:
        return "No running service belongs to these packages."
    return "These services can restart: " + ", ".join(record["services"]) + "."


def words(record):
    """What the person reads before the yes: the whole change."""
    later = sum(row["reason"] == "next-round" for row in record["left_out"])
    return "\n".join([
        f"{record['title']}?", "",
        *(f"{c['name']}  {c['from']} -> {c['to']}" for c in record["changes"]), "",
        "They install now, not in tonight's Ubuntu run." if record["security"] else "They install now.", touches(record),
        *([f"{count(later, 'more security update')} can follow after this."] if later else []),
        *(["The server had no time to check what each one needs. If one is missing, it changes nothing and says so."]
          if record["unchecked"] else []),
        "There is no automatic way back: Ubuntu can have removed the old version.",
        "The server itself does not restart."
        + (" It already waits for a restart." if record["restart_waits"] else "")])


# --- The window ------------------------------------------------------------------------

def window(record):
    """The command that shows the change and exits 0 only for the person's yes, or None."""
    text, title = words(record), "Siteworthy"
    if sys.platform == "darwin" and os.access(OSASCRIPT, os.X_OK):
        # No is the default button, and closing or waiting is a no.
        return [OSASCRIPT, "-e", "on run a", "-e", "activate",
                "-e", 'set r to display dialog (item 1 of a) with title (item 2 of a) buttons {"Not now", "Install now"} '
                      f'default button "Not now" cancel button "Not now" giving up after {WINDOW_SECONDS}',
                "-e", 'if gave up of r or button returned of r is not "Install now" then error number -128',
                "-e", "end run", text, title]
    if sys.platform.startswith("linux") and (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")) \
            and os.access(ZENITY, os.X_OK):
        return [ZENITY, "--question", "--no-markup", "--default-cancel", "--title", title, "--text", text,
                "--ok-label", "Install now", "--cancel-label", "Not now", "--timeout", str(WINDOW_SECONDS)]
    return None


def says_yes(command):
    try:
        return subprocess.run(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                              timeout=WINDOW_SECONDS + 30).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def not_expired(record):
    return stamp(now()) < record["expires_at"]


def start(plan_id, drafter=None):
    record = load(plan_id)
    if record["state"] != "planned":
        return status(plan_id)
    if not not_expired(record):
        return status(plan_id)
    own = f"Approve it in your own terminal: {TERMINAL} {plan_id}"
    if window(record) is None:
        raise gate.Failed(f"this computer cannot show the approval window. {own}")
    try:
        changes.key_asks()
        with changes.key_window():
            pass
    except gate.Failed as problem:
        raise gate.Failed(f"{problem}. {own}") from None
    turn = take_turn()
    if turn is None:
        raise gate.Failed("another action waits for your approval or runs. Finish that one first")
    try:
        if load(plan_id)["state"] != "planned":
            return status(plan_id)
        record.update(state="waiting-for-you", text="Read the Siteworthy window on your computer.", drafter=drafter or {})
        save(record)
        subprocess.Popen([sys.executable, "-I", "-B", str(Path(__file__).resolve()), "run", plan_id, str(turn)],
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         start_new_session=True, pass_fds=(turn,), cwd="/")
    except OSError:
        record.update(state="failed", text="The approval window did not open. Nothing was sent.", ended_at=stamp(now()))
        save(record)
    finally:
        os.close(turn)
    return public(record)


# --- The one change ------------------------------------------------------------------

def request_of(record):
    """The exact bytes that the person approves: the packages in the window, nothing else."""
    return json.dumps({"version": "server-packages-request-v1", "packages": [
        {k: c[k] for k in ("name", "architecture", "from", "to")} for c in record["changes"]]}, separators=(",", ":"))


def finish(record, state, text, **more):
    record.update(state=state, text=text, ended_at=stamp(now()), **more)
    save(record)


def carry_out(record, yes, child):
    """Ask, sign, send and keep the result. gate.run checks the chain, the key and the receipt."""
    lines = []

    def answer(name, host):
        # The gate that the plan was made with, and an approval that is still in time.
        if host != record["host"] or not yes() or not not_expired(record):
            return False
        record.update(state="running", text="Approved. Your key signs it, then the server installs.", started_at=stamp(now()))
        save(record)
        return True

    try:
        code = gate.run(UPDATE, prepared=({"request": request_of(record)}, {"request": record["title"]}),
                        yes=answer, say=lines.append, child=child, strict=True, drafter=record.get("drafter"),
                        at=record["host"])
    except gate.NotSent as problem:
        return finish(record, "declined", f"Nothing was sent. {problem}")
    except (gate.Failed, gate.summary.Refused, gate.Broken, OSError) as problem:
        if record["state"] != "running":
            return finish(record, "failed", f"Nothing was sent. {changes.explain(problem)}")
        return finish(record, "uncertain", "The connection broke after your approval. Look at the server before you try again.")
    if record["state"] != "running":
        if not not_expired(record):
            return finish(record, "expired", "This plan ended before you approved it. Nothing was sent.")
        return finish(record, "declined", "You did not approve it. Nothing was sent.")
    settle(record, code, lines)


def settle(record, code, lines):
    result = None
    for line in lines:
        if line.startswith("  | {"):
            with contextlib.suppress(ValueError):
                value = json.loads(line[4:])
                if isinstance(value, dict) and value.get("version") == "server-packages-result-v1":
                    result = value
    ours = [line for line in lines if not line.startswith("  | ")]
    receipt = next((line for line in ours if line.startswith("Receipt: ")), None)
    if result is None:
        if code == 3 and ours and ours[-1].startswith("Refused by the gate"):
            return finish(record, "failed", f"{ours[-1]}")
        return finish(record, "uncertain", "The server did not say how it ended. It may still run. Look at the server "
                      "before you try again.", receipt=receipt)
    old = [s for s in result.get("old_files") or [] if isinstance(s, str) and SERVICE.fullmatch(s)]
    restart = result.get("restart_server") is True
    why = WHY.get(result.get("reason"), "")
    if result["state"] == "installed" and code == 0:
        text = f"Installed on {record['server']}."
        if result.get("apt_exit"):
            text += " Apt reported a problem after that. Its log is with the server's update records."
        if restart:
            text += f" {record['server']} has to restart before all of it is in use. That is a separate decision."
        elif old:
            text += " These services still use old files until they restart: " + ", ".join(old) + "."
        return finish(record, "done", text, receipt=receipt, needs_restart=restart, old_files=old)
    if result["state"] == "refused":
        return finish(record, "failed", f"Nothing was changed. {why}".strip(), receipt=receipt)
    if result["state"] == "failed":
        kept = [p["name"] for p in result["packages"] if p.get("now") != p.get("to") and NAME.fullmatch(p["name"])]
        still = f" Still the old version: {', '.join(kept)}." if kept else ""
        return finish(record, "failed", f"Not everything was installed. {why}".strip() + still, receipt=receipt,
                      needs_restart=restart, old_files=old)
    # "installed" that the gate did not confirm is uncertain as well.
    finish(record, "uncertain", f"The server cannot say that the update is complete. {why} A person has to look at it "
           "before anything else is installed.", receipt=receipt)


def run_in_window(plan_id):
    record = load(plan_id)
    if record["state"] != "waiting-for-you":
        return 1
    command = window(record)
    with changes.key_window() as child:
        carry_out(record, lambda: command is not None and says_yes(command), child)
    return 0


def approve(plan_id):
    """`siteworthy-gate approve <plan>`: the same, in the person's own terminal."""
    turn = take_turn()
    if turn is None:
        raise gate.Failed("another action waits for your approval or runs. Finish that one first")
    try:
        record = load(plan_id)
        if record["state"] != "planned" or not not_expired(record):
            raise gate.Failed("this plan is used or too old; make a new one")
        changes.key_asks()
        print(words(record) + "\n", flush=True)
        record.update(state="waiting-for-you", text="Answer in your terminal.")
        save(record)
        carry_out(record, lambda: gate.ask(UPDATE, record["host"]), {})
        print(record["text"])
        return {"done": 0, "uncertain": 4}.get(record["state"], 3)
    finally:
        os.close(turn)


# --- The state ------------------------------------------------------------------------

def public(record):
    return {"version": "siteworthy-action-status-v1", **{k: record[k] for k in (
        "plan_id", "kind", "server", "title", "state", "text", "started_at", "ended_at", "receipt", "needs_restart",
        "old_files")}}


def status(plan_id):
    record = load(plan_id)
    if record["state"] in OPEN or record["state"] == "planned" and not not_expired(record):
        turn = take_turn()
        if turn is not None:  # nobody works on it, so read again what was last written
            try:
                record = load(plan_id)
                if record["state"] == "running":
                    finish(record, "uncertain", "Siteworthy stopped on this computer after your approval. The server may have "
                           "gone on. Look at the server before you try again.")
                elif record["state"] == "waiting-for-you":
                    finish(record, "expired", "The window closed without an answer. Nothing was sent.")
                elif record["state"] == "planned":
                    finish(record, "expired", "This plan is too old. Nothing was sent.")
            finally:
                os.close(turn)
    return public(record)


# --- The tools ------------------------------------------------------------------------

def sentence(value):
    if value.get("possible") is False:
        return value["text"]
    if "state" in value:
        return f"{value['title']}: {value['state']}. {value['text']}".strip()
    return (f"{value['title']}: possible. {value['touches']} Nothing was changed. action_start opens the approval window; "
            "only the person can approve.")


def call(name, arguments, server, argv, drafter=None):
    """The MCP result of one of the three tools."""
    try:
        if not isinstance(arguments, dict) or not available(argv):
            raise Not("not-set-up", "Changes from here are not set up for this server.")
        allowed = {"kind", "target"} if name == "action_plan" else {"plan_id"}
        if arguments.keys() - {"_meta"} != allowed:
            raise gate.Failed(f"{name} takes " + " and ".join(sorted(allowed)))
        if name == "action_plan":
            value = make_plan(arguments["kind"], arguments["target"], server, argv)
        elif name == "action_start":
            value = start(arguments["plan_id"], drafter)
        else:
            value = status(arguments["plan_id"])
    except Not as refusal:
        value = refusal.value
    except Exception as problem:  # noqa: BLE001 - every problem is an answer; the text is ours
        text = changes.explain(problem)
        return {"content": [{"type": "text", "text": text}], "structuredContent": {"error": text}, "isError": True}
    return {"content": [{"type": "text", "text": sentence(value)}], "structuredContent": value, "isError": False}


def main(argv):
    if len(argv) == 3 and argv[0] == "run":
        os.set_inheritable(int(argv[2]), False)  # the turn is this process's alone: ssh must not keep it
        try:
            return run_in_window(argv[1])
        except Exception as problem:  # noqa: BLE001 - nobody reads this process; the record has to say it
            record = load(argv[1])
            if record["state"] == "waiting-for-you":
                finish(record, "failed", f"Nothing was sent. {changes.explain(problem)}")
            elif record["state"] == "running":
                finish(record, "uncertain", "Siteworthy stopped on this computer after your approval. Look at the server "
                       "before you try again.")
            return 1
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
