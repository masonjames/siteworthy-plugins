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
import hashlib
import json
import os
import re
import shlex
import shutil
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
BACKUPS, TEST, DOWNLOAD = "app-backup-list", "app-backup-test", "app-backup-download"
RESTORE, UNDO = "app-backup-restore", "app-backup-undo"
IMAGES, IMAGE = "app-image-list", "app-image-update"
KINDS = ("update-packages", "backups", "app-updates")  # what a page may ask for first; the two lists say which of the rest there are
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
APP = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,99}")
APP_SERVICE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,99}")
IMAGE_REF = re.compile(r"[a-z0-9][A-Za-z0-9._:/-]{0,254}@sha256:[0-9a-f]{64}")
TRIAL_END = re.compile(r"(failed|unverified):[a-z0-9-]{1,60}")
BACKUP_ID = re.compile(r"capture_[0-9a-f]{32}")
RESTORE_ID = re.compile(r"[0-9a-f]{32}")
WORK_FOLDER = re.compile(r"/[A-Za-z0-9/_.-]{1,200}")
SENT = re.compile(r"  \| siteworthy: app-backup-download: sent ([0-9]{1,15}) bytes sha256 ([0-9a-f]{64})")
ZENITY = "/usr/bin/zenity"
OSASCRIPT = "/usr/bin/osascript"
TERMINAL = f"sh {shlex.quote(str(Path(__file__).resolve().parents[1] / 'scripts' / 'siteworthy-gate'))} approve"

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
    tool("action_plan", "Plan a server change",
         "Use this when the person wants to install Ubuntu updates or an app's update now, or to test, download or restore an app's backup. Reads "
         "the exact change from this server and whether it is possible. Changes nothing. update-packages takes packages, "
         "or security: true for all security updates. backups takes an empty target and lists each app's last backup. "
         "backup-test and backup-download take app and backup_id from that list. with_passwords: true adds the app's "
         "settings to a download: only when the person asks for them. backup-restore takes app and backup_id too and puts that "
         "backup in the place of the real app's data. skip_test: true skips the test on a copy first: only when the person "
         "asks for that. restore-undo takes app and restore_id from that list. app-updates takes an empty target and lists the apps "
         "with a newer image. update-app takes app, service, from and to from that list. after_failed_trial is the plan_id "
         "of an update that stopped because its trial did not pass: only when the person wants it anyway.",
         {"type": "object", "additionalProperties": False, "required": ["kind", "target"], "properties": {
             "kind": {"type": "string", "enum": ["update-packages", "backups", "backup-test", "backup-download",
                                               "backup-restore", "restore-undo",
                                               "app-updates", "update-app"]},
             "target": {"type": "object", "additionalProperties": False, "properties": {
                 "security": {"type": "boolean"},
                 "app": {"type": "string"}, "backup_id": {"type": "string"}, "with_passwords": {"type": "boolean"},
                 "skip_test": {"type": "boolean"}, "restore_id": {"type": "string", "pattern": "^[0-9a-f]{32}$"},
                 "service": {"type": "string"}, "from": {"type": "string"}, "to": {"type": "string"},
                 "after_failed_trial": {"type": "string", "pattern": "^act_[0-9a-f]{32}$"},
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
    """End what died without a word, with the part of a download that it left. Then delete old records."""
    for path in folder().glob("act_*.json"):
        with contextlib.suppress(OSError, ValueError, KeyError, gate.Failed):
            if load(path.stem)["state"] in OPEN:
                status(path.stem)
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


def works_here(host):
    """Whether an approved action of this computer runs on that server now. The gate does one thing at a
    time, so a read would only wait for it. Without a running record nobody's turn is touched."""
    running = False
    for path in folder().glob("act_*.json"):
        with contextlib.suppress(OSError, ValueError, gate.Failed):
            record = load(path.stem)
            running = running or record["state"] == "running" and record["host"] == host
    turn = take_turn() if running else None
    if turn is not None:  # it stopped without a word; the server can be free
        os.close(turn)
    return running and turn is None


# --- The plan ----------------------------------------------------------------------

def read_server(values, name, version, older):
    """What one of the gate's reads says, through the reader key."""
    if works_here(values["host"]):
        raise Not("busy", "Something that you approved runs on this server now. This can go on when it is done.", "wait")
    try:
        result = subprocess.run(gate.ssh_argv(values, gate.READER_KEY, name, True), stdin=subprocess.DEVNULL,
                                capture_output=True, timeout=240)
    except (OSError, subprocess.TimeoutExpired):
        raise gate.Failed("the server did not answer") from None
    if result.returncode == 255:
        raise gate.Failed("could not reach the server's gate")
    answer = gate.gate_answer(result.stderr, name)
    if answer and answer[0] == "refused":
        if answer[1] in BLOCKED:
            raise Not(*BLOCKED[answer[1]])
        if answer[1] in ("command-not-named", "command-not-allowed"):
            raise Not("not-set-up", older)
        raise gate.Failed(f"the gate refused the read ({answer[1]})")
    try:
        plan = json.loads(result.stdout)
    except ValueError:
        plan = None
    if result.returncode != 0 or not isinstance(plan, dict) or plan.get("version") != version:
        raise gate.Failed("the server did not give its list")
    return plan


def ask_server(values):
    """The server's own list of updates."""
    plan = read_server(values, PLAN, "server-packages-plan-v1",
                       "This server's Siteworthy is older than this plugin. Update the server first.")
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


def moment(text):
    """A time that the server wrote, or None. Go writes parts of a second, which Python 3.9 can't read."""
    try:
        return datetime.strptime(re.sub(r"\.[0-9]+Z$", "Z", text), "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return None


def copy_note(presence):
    """What to say when the server did not see this backup in the storage in the last two nights, or None."""
    return None if presence == "present" else {
        "absent": "The last check did not find this whole backup in your storage.",
        "incomplete": "The last check found a part of this backup with the wrong size in your storage.",
    }.get(presence, "Siteworthy does not know if this backup is still in your storage.")


def backups_of(values):
    """Each app's last stored backup, as the server's own result file has it."""
    found = []
    for app in read_server(values, BACKUPS, "app-backup-list-v1", "This server's gate can't test or download backups. "
                           "The install has to name its app backups.").get("apps") or []:
        name, last, test = app["untrusted_app_name"], app["last_backup"], app["last_restore_test"]
        if not APP.fullmatch(name) or not last or not BACKUP_ID.fullmatch(last["capture_id"]):
            continue
        same = bool(test) and test["capture_id"] == last["capture_id"]
        tested = moment(test["tested_at"]) if test else None
        put = app.get("restore")
        if put and not (RESTORE_ID.fullmatch(put["restore_id"]) and moment(put["restored_at"]) and moment(put["captured_at"])
                        and moment(put["keep_until"])):
            raise gate.Failed("the server did not give its list")
        found.append({"app": name, "id": last["capture_id"], "at": stamp(moment(last["started_at"])),
                      # An older server does not say it, so it is not known.
                      "bytes": int(last["sealed_bytes"]), "copy_note": copy_note(app.get("last_backup_presence")),
                      "last_test": test["state"] if test and test["state"] in ("passed", "failed", "unverified", "uncertain")
                      else "never", "tested_at": stamp(tested) if tested else None, "tested_this_one": same,
                      # An older server has no such field, and no restore.
                      "can_restore": "restore" in app and not (put and put["state"] != "restored"),
                      "restore": put and {"id": put["restore_id"], "state": "restored" if put["state"] == "restored" else "uncertain",
                                          "backup_at": stamp(moment(put["captured_at"])), "at": stamp(moment(put["restored_at"])),
                                          "undo_until": stamp(moment(put["keep_until"]))}})
    return found


def noted(backup, text):
    return " ".join(filter(None, (backup.get("copy_note"), text)))


def list_backups(target, server, argv):
    if target != {}:
        raise gate.Failed("backups takes an empty target")
    values = gate.gate_values(gate.reaches(argv) or "")
    forget_old()
    found = backups_of(values)
    return {"version": "siteworthy-backups-v1", "possible": True, "kind": "backups", "server": server or values["host"],
            "backups": found}


def plan_backup(kind, target, server, argv):
    allowed = {"app", "backup_id"} | ({"with_passwords"} if kind == "backup-download" else set())
    if (not isinstance(target, dict) or target.keys() - allowed or not isinstance(target.get("with_passwords", False), bool)
            or not all(isinstance(target.get(k), str) for k in ("app", "backup_id"))
            or not APP.fullmatch(target["app"]) or not BACKUP_ID.fullmatch(target["backup_id"])):
        raise gate.Failed("target takes " + ", ".join(sorted(allowed)) + ", as the list of backups shows them")
    values = gate.gate_values(gate.reaches(argv) or "")
    backup = next((b for b in backups_of(values) if (b["app"], b["id"]) == (target["app"], target["backup_id"])), None)
    if backup is None:
        raise Not("changed", f"This is not the last stored backup of {target['app']} any more. Read the list again.")
    download, passwords, where = kind == "backup-download", target.get("with_passwords", False), server or values["host"]
    if download and shutil.disk_usage(gate.home()).free < backup["bytes"] * 11 // 10 + (1 << 30):
        raise Not("not-set-up", "This computer has too little free disk space for this backup.")
    record = {"version": VERSION, "plan_id": "act_" + os.urandom(16).hex(), "kind": kind, "server": where,
              "host": values["host"], "title": (f"Download the backup of {backup['app']} from {where}" if download else
                                                f"Test the backup of {backup['app']} on {where}"),
              "backup": backup, "passwords": passwords, "file": None, "expires_at": stamp(now() + timedelta(minutes=PLAN_MINUTES)),
              "state": "planned", "text": "", "started_at": None, "ended_at": None, "receipt": None, "needs_restart": None,
              "old_files": []}
    forget_old()
    save(record)
    return {"version": "siteworthy-action-plan-v1", "plan_id": record["plan_id"], "possible": True, "kind": kind,
            "server": where, "title": record["title"], "changes": [], "left_out": [], "overrides": [],
            "touches": noted(backup, "Nothing on the server changes." if download else "The real app stays as it is."), "services": [],
            "way_back": "not-needed", "loses": None, "backup": backup, "with_passwords": passwords,
            "expires_at": record["expires_at"]}


def plan_restore(kind, target, server, argv):
    """Put a backup in the place of the real app's data, or get back the data that it replaced."""
    undo = kind == "restore-undo"
    key, shape = ("restore_id", RESTORE_ID) if undo else ("backup_id", BACKUP_ID)
    if (not isinstance(target, dict) or target.keys() - {"app", key} - (set() if undo else {"skip_test"})
            or not isinstance(target.get("skip_test", False), bool) or not all(isinstance(target.get(k), str) for k in ("app", key))
            or not APP.fullmatch(target["app"]) or not shape.fullmatch(target[key])):
        raise gate.Failed(f"target takes app and {key}, as the list of backups shows them" + ("" if undo else ", and skip_test"))
    values = gate.gate_values(gate.reaches(argv) or "")
    app = target["app"]
    backup = next((b for b in backups_of(values) if b["app"] == app), None)
    if backup is None or not undo and backup["id"] != target[key]:
        raise Not("changed", f"This is not the last stored backup of {app} any more. Read the list again.")
    put = backup["restore"]
    if put and put["state"] == "uncertain":
        raise Not("uncertain-earlier-change", f"An earlier restore of {app} has no clear end. A person has to look at it first.",
                  "plan-with-figaro")
    if undo and (not put or put["id"] != target[key] or put["undo_until"] <= stamp(now())):
        raise Not("changed", f"The data that this restore of {app} replaced is not kept any more.")
    if not backup["can_restore"]:
        raise Not("not-set-up", "This server's Siteworthy is older than this plugin. Update the server first.")
    where, passed = server or values["host"], backup["tested_this_one"] and backup["last_test"] == "passed"
    record = {"version": VERSION, "plan_id": "act_" + os.urandom(16).hex(), "kind": kind, "server": where, "host": values["host"],
              "title": f"Undo the restore of {app} on {where}" if undo else f"Restore the backup of {app} on {where}",
              "backup": backup, "passed": passed, "skip_test": target.get("skip_test", False) and not passed, "trial": None,
              "expires_at": stamp(now() + timedelta(minutes=PLAN_MINUTES)), "state": "planned", "text": "", "started_at": None,
              "ended_at": None, "receipt": None, "needs_restart": None, "old_files": []}
    forget_old()
    save(record)
    return {"version": "siteworthy-action-plan-v1", "plan_id": record["plan_id"], "possible": True, "kind": kind, "server": where,
            "title": record["title"], "changes": [], "left_out": [],
            "overrides": [{"code": "test", "text": NO_TEST}] if record["skip_test"] else [],
            "touches": noted({} if undo else backup, "The app stops for a short time and starts again with the other data."), "services": [],
            "way_back": "none" if undo else "7-days", "loses": loses(record), "backup": backup, "expires_at": record["expires_at"]}


NO_TEST = "This backup did not pass a test. Siteworthy does not know if it works."


def loses(record):
    since = record["backup"]["restore"]["at"] if record["kind"] == "restore-undo" else record["backup"]["at"]
    return f"Everything that {record['backup']['app']} saved from {local(since)} until now ({local(stamp(now()))})."


def restore_words(record):
    backup, app = record["backup"], record["backup"]["app"]
    lose = f"YOU LOSE: {loses(record)}"
    if record["kind"] == "restore-undo":
        put = backup["restore"]
        return "\n".join([
            f"{record['title']}?", "", f"Restored: {local(put['at'])}", f"From the backup of: {local(put['backup_at'])}", "", lose,
            "No button brings that back.", "",
            f"The server stops {app}, gives it back the data from before the restore, and starts it with the version and settings "
            "it has now. The app is offline for that time.",
            "No other change can start on this server until it is done."])
    put = backup["restore"]
    test = ("The server does not test this backup again: it passed." if record["passed"] else
            "The server does NOT test this backup first." if record["skip_test"] else
            "The server first restores this backup in a closed copy. If that does not pass, the real app is not touched.")
    return "\n".join([
        *([NO_TEST.upper(), ""] if record["skip_test"] else []), *backup_facts(record), lose,
        *([f"After this you can't undo the earlier restore of {local(put['at'])} any more. The data from before it is then out of reach."]
          if put and put["undo_until"] > stamp(now()) else []), "",
        f"1. {test}", f"2. It stops {app} and puts its data aside, for 7 days. Until then you can undo this.",
        "3. It puts the backup's data in and starts the app with the version and settings it has now.",
        "4. If the app does not work then, its own data comes back by itself.",
        "This can take more than an hour. The app is offline only for steps 2 to 4.",
        "No other change can start on this server until it is done."])


# Why the server can't say whether an app has a newer version.
NO_OFFER = {
    "no-version": "Docker does not know its version: Dokploy built it here, or its tag was downloaded again since it started.",
    "database": "It is a database, so plan its update first.",
    "private": "Its registry wants a password, or does not have this tag.",
    "no-tag": "It is fixed to one exact version.",
    "no-name": "Its image has no name.",
    "more-images": "It runs two different versions now. An update may be going on.",
    "other-architecture": "The newer version is not made for this server.",
    **dict.fromkeys(("rate-limit", "no-answer", "not-asked"), "Its registry did not answer. Try again later."),
}


def updates_of(values):
    """(the list, one row for each service of each app) as the server read it from the registries now."""
    found = read_server(values, IMAGES, "app-images-v1", "This server's gate can't update apps. The install has to name "
                        "the update-only key of its Dokploy.")
    rows = []
    for s in found.get("services") or []:
        app, service, before = s["untrusted_app_name"], s["untrusted_service"], s["before"]
        if not APP.fullmatch(app) or not APP_SERVICE.fullmatch(service):
            continue
        newer = s["state"] == "newer" and bool(IMAGE_REF.fullmatch(s["from"]) and IMAGE_REF.fullmatch(s["to"]))
        state = "newer" if newer else "current" if s["state"] == "current" else "unknown"
        made, till = moment(s["made_at"]), moment(s["waits_till"])
        rows.append({"app": app, "service": service, "image": gate.plain(s["image"])[:255], "state": state,
                     "from": s["from"] if newer else None, "to": s["to"] if newer else None,
                     "made_at": stamp(made) if made else None, "waits_till": stamp(till) if made and till else None,
                     "text": NO_OFFER.get(s["reason"], "The server could not read it.") if state == "unknown" else "",
                     "returned_before": before == "returned"})
    return found, rows


def list_updates(target, server, argv):
    if target != {}:
        raise gate.Failed("app-updates takes an empty target")
    values = gate.gate_values(gate.reaches(argv) or "")
    forget_old()
    found, rows = updates_of(values)
    return {"version": "siteworthy-app-updates-v1", "possible": True, "kind": "app-updates", "server": server or values["host"],
            "incomplete": found.get("incomplete") is True, "services": rows}


def waits(offer):
    """What the yes skips of the 3-day wait, for the person."""
    till = moment(offer["waits_till"])
    if till is None:
        return "This version does not say when it was made, so nobody knows if the 3-day wait is over."
    left = (till - now()).total_seconds()
    return f"Skips {count(int(left // 3600) + 1, 'hour')} of the 3-day wait." if left > 0 else ""


def plan_update(target, server, argv):
    names, again = ("app", "service", "from", "to"), "after_failed_trial"
    if (not isinstance(target, dict) or target.keys() - {again} != set(names) or not all(isinstance(v, str) for v in target.values())
            or not APP.fullmatch(target["app"]) or not APP_SERVICE.fullmatch(target["service"])
            or not IMAGE_REF.fullmatch(target["from"]) or not IMAGE_REF.fullmatch(target["to"])):
        raise gate.Failed("target takes app, service, from and to, as the list of app updates shows them")
    values, despite = gate.gate_values(gate.reaches(argv) or ""), "none"
    if again in target:  # how the trial ended comes from its own result, never from the caller
        earlier = load(target[again])
        despite = earlier.get("trial") or ""
        if (earlier["kind"], earlier["host"]) != ("update-app", values["host"]) or not TRIAL_END.fullmatch(despite) \
                or any(earlier["offer"][k] != target[k] for k in names):
            raise gate.Failed("after_failed_trial is not an update of this app to this version that its trial stopped")
    offer = next((r for r in updates_of(values)[1] if r["state"] == "newer" and all(r[k] == target[k] for k in names)), None)
    if offer is None:
        raise Not("changed", f"{target['app']} or its newer version has changed since this list was read. Read it again.")
    where = server or values["host"]
    record = {"version": VERSION, "plan_id": "act_" + os.urandom(16).hex(), "kind": "update-app", "server": where,
              "host": values["host"], "title": f"Update {offer['app']} on {where}", "offer": offer, "despite": despite,
              "waits": waits(offer), "trial": None, "expires_at": stamp(now() + timedelta(minutes=PLAN_MINUTES)),
              "state": "planned", "text": "", "started_at": None, "ended_at": None, "receipt": None, "needs_restart": None,
              "old_files": []}
    overrides = [{"code": "wait", "text": record["waits"]}] if record["waits"] else []
    if despite != "none":
        overrides.append({"code": "trial", "text": f"Goes on although the trial on a copy did not pass ({despite.replace(':', ', ')})."})
    if offer["returned_before"]:
        overrides.append({"code": "returned", "text": BEFORE})
    forget_old()
    save(record)
    return {"version": "siteworthy-action-plan-v1", "plan_id": record["plan_id"], "possible": True, "kind": "update-app",
            "server": where, "title": record["title"], "changes": [{"name": f"{offer['app']}/{offer['service']}", "from": offer["from"],
                                                                    "to": offer["to"]}],
            "left_out": [], "overrides": overrides, "touches": "The app pauses for its backup and restarts for the update.",
            "services": [], "way_back": "automatic", "loses": None, "backup": None, "expires_at": record["expires_at"]}


BEFORE = "This version was tried on this app before. The app got worse, and the old version came back."


def update_words(record):
    offer = record["offer"]
    first = []
    if record["despite"] != "none":
        first = [f"THE TRIAL OF THIS UPDATE DID NOT PASS ({record['despite'].replace(':', ', ')}). THE REAL APP CAN BREAK.", ""]

    def short(image):
        return image.rsplit("@sha256:", 1)[1][:12]
    return "\n".join(first + [
        f"{record['title']}?", "",
        f"{offer['service']}: {offer['image']}", f"{short(offer['from'])} -> {short(offer['to'])}",
        *([f"Made: {local(offer['made_at'])}"] if offer["made_at"] else []),
        *([record["waits"]] if record["waits"] else []), *([BEFORE] if offer["returned_before"] else []), "",
        "1. The server makes a new backup. The app pauses for that.",
        "2. It tries the new version on a closed copy. " + (
            "If that ends as it did before, it goes on. If it ends in another way, it stops." if first else
            "If that does not pass, the real app is not updated."),
        "3. It updates the real app. If the app gets worse, the old version comes back by itself.",
        "The old version does not bring back old data: only the backup has it.",
        "This can take more than an hour. No other change can start on this server until it is done."])


def make_plan(kind, target, server, argv):
    if kind == "app-updates":
        return list_updates(target, server, argv)
    if kind == "update-app":
        return plan_update(target, server, argv)
    if kind == "backups":
        return list_backups(target, server, argv)
    if kind in TYPED:
        return plan_restore(kind, target, server, argv)
    if kind in ("backup-test", "backup-download"):
        return plan_backup(kind, target, server, argv)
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
              "unchecked": [o["name"] for o in offers if o.get("unchecked") is True],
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


def size(n):
    for unit in ("bytes", "KB", "MB"):
        if n < 1000:
            break
        n /= 1000
    else:
        unit = "GB"
    return f"{n:.0f} {unit}" if n >= 10 or unit == "bytes" else f"{n:.1f} {unit}"


def local(text):
    at = moment(text)
    return at.astimezone().strftime("%Y-%m-%d %H:%M") if at else "an unknown time"


def backup_facts(record):
    backup = record["backup"]
    tested = ("never" if backup["last_test"] == "never" else f"{backup['last_test']}, {local(backup['tested_at'])}"
              + ("" if backup["tested_this_one"] else ", an earlier backup"))
    return [f"{record['title']}?", "", f"Backup of: {local(backup['at'])}", f"Size: about {size(backup['bytes'])}",
            f"Last restore test: {tested}", *([backup["copy_note"]] if backup.get("copy_note") else []), ""]


def backup_words(record):
    lines = backup_facts(record)
    if record["kind"] == "backup-test":
        return "\n".join(lines + [
            "The server restores it into a closed copy beside the real app, checks it and removes it.",
            "The real app stays as it is. The copy uses memory and disk space like the real app while it runs."])
    file = "~/" + str(Path(record["file"]).relative_to(gate.home())) if record["file"] else "your Downloads folder"
    return "\n".join(lines + [
        f"It comes straight from your server to this computer: {file}",
        "THE APP'S SETTINGS GO ALONG, WITH ITS PASSWORDS IN PLAIN TEXT." if record["passwords"] else
        "The app's settings, with its passwords, are left out.",
        "The file is not encrypted. The databases and files in it can hold passwords and people's data too.",
        "No other change can start on this server until it is done."])


def unchecked_note(record):
    unchecked = record.get("unchecked")
    if not unchecked:
        return ""
    if unchecked is True or (len(unchecked) == len(record["changes"]) and len(record["changes"]) > 1):
        what = "what each one needs"
    else:
        names = list(dict.fromkeys(unchecked))
        what = f"what {names[0]} needs" if len(names) == 1 else f"what these need: {', '.join(names)}"
    return f"The server had no time to check {what}. If one is missing, it changes nothing and says so."


def words(record):
    """What the person reads before the yes: the whole change."""
    if record["kind"] == "update-app":
        return update_words(record)
    if record["kind"] in TYPED:
        return restore_words(record)
    if record["kind"] != "update-packages":
        return backup_words(record)
    later = sum(row["reason"] == "next-round" for row in record["left_out"])
    note = unchecked_note(record)
    return "\n".join([
        f"{record['title']}?", "",
        *(f"{c['name']}  {c['from']} -> {c['to']}" for c in record["changes"]), "",
        "They install now, not in tonight's Ubuntu run." if record["security"] else "They install now.", touches(record),
        *([f"{count(later, 'more security update')} can follow after this."] if later else []),
        *([note] if note else []),
        "There is no automatic way back: Ubuntu can have removed the old version.",
        "The server itself does not restart."
        + (" It already waits for a restart." if record["restart_waits"] else "")])


# --- The window ------------------------------------------------------------------------

LABELS = {"update-packages": "Install now", "update-app": "Update now", "backup-test": "Test now", "backup-download": "Download",
          "backup-restore": "Restore now", "restore-undo": "Undo now"}
TYPED = ("backup-restore", "restore-undo")  # the yes for these is the app's name, typed by the person
TYPE_IT = "To go on, type the app's name here:"


def window(record):
    """The command that shows the change and exits 0 only for the person's yes, or None."""
    label = LABELS[record["kind"]]
    text, title = words(record), "Siteworthy"
    app = record["backup"]["app"] if record["kind"] in TYPED else None
    if sys.platform == "darwin" and os.access(OSASCRIPT, os.X_OK):
        # No is the default button, and closing or waiting is a no.
        if app:  # another name than the app's only shows the window again
            return [OSASCRIPT, "-e", "on run a", "-e", "activate", "-e", "repeat",
                    "-e", 'set r to display dialog (item 1 of a) with title (item 2 of a) default answer "" buttons {"Not now", (item 3 of a)} '
                          f'default button "Not now" cancel button "Not now" giving up after {WINDOW_SECONDS}',
                    "-e", 'if gave up of r or button returned of r is not (item 3 of a) then error number -128',
                    "-e", "considering case", "-e", "if text returned of r is (item 4 of a) then exit repeat", "-e", "end considering",
                    "-e", "end repeat", "-e", "end run", f"{text}\n\n{TYPE_IT} {app}", title, label, app]
        return [OSASCRIPT, "-e", "on run a", "-e", "activate",
                "-e", 'set r to display dialog (item 1 of a) with title (item 2 of a) buttons {"Not now", (item 3 of a)} '
                      f'default button "Not now" cancel button "Not now" giving up after {WINDOW_SECONDS}',
                "-e", 'if gave up of r or button returned of r is not (item 3 of a) then error number -128',
                "-e", "end run", text, title, label]
    if sys.platform.startswith("linux") and (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")) \
            and os.access(ZENITY, os.X_OK):
        asks = [ZENITY, "--question", "--no-markup", "--default-cancel", "--title", title, "--text", text,
                "--ok-label", label, "--cancel-label", "Not now", "--timeout", str(WINDOW_SECONDS)]
        if app:  # a second window takes the name
            return ["/bin/sh", "-c", 'n=$1; z=$2; shift 2; "$z" "$@" && [ "$("$z" --entry --title Siteworthy --text '
                    f'"{TYPE_IT}" --timeout {WINDOW_SECONDS})" = "$n" ]', "sh", app, *asks]
        return asks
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


def landing(name):
    """(a new private file, its path) where the person looks for a download."""
    problem = None
    for place in (gate.home() / "Downloads", gate.home() / "Siteworthy"):
        try:
            if place.name == "Siteworthy":
                with contextlib.suppress(FileExistsError):
                    place.mkdir(0o700)
            path = place / (name + ".part")
            return os.fdopen(os.open(path, os.O_RDWR | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600), "w+b"), path
        except OSError as error:  # no such folder, or macOS keeps it from this app
            problem = error
    raise gate.Failed("this computer has no folder for the download") from problem


def drop(record):
    """Remove a download that is not whole."""
    if record["kind"] == "backup-download" and record["file"] and record["state"] != "done":
        with contextlib.suppress(OSError):
            os.unlink(record["file"] + ".part")


def call_of(record):
    """(the gate's command, its request, what each document is, the words while it runs)."""
    if record["kind"] == "update-packages":
        return UPDATE, {"request": request_of(record)}, {"request": record["title"]}, \
            "Approved. Your key signs it, then the server installs."
    if record["kind"] == "update-app":
        offer = record["offer"]
        return IMAGE, {"app": offer["app"], "service": offer["service"], "from": offer["from"].rsplit(":", 1)[1],
                       "to": offer["to"].rsplit(":", 1)[1], "despite": record["despite"]}, {}, \
            "Approved. Your key signs it, then the server backs up the app, tries the new version on a copy and updates it."
    fields = {"app": record["backup"]["app"], "capture": record["backup"]["id"]}
    if record["kind"] == "backup-restore":
        return RESTORE, {**fields, "trial": "skip" if record["skip_test"] else "run"}, {}, \
            "Approved. Your key signs it, then the server gets the backup" + ("" if record["passed"] or record["skip_test"] else
                                                                            ", tests it on a copy") + " and restores the app."
    if record["kind"] == "restore-undo":
        return UNDO, {"app": fields["app"], "restore": record["backup"]["restore"]["id"]}, {}, \
            "Approved. Your key signs it, then the server gives the app its earlier data back."
    if record["kind"] == "backup-test":
        return TEST, fields, {}, "Approved. Your key signs it, then the server restores a copy and checks it."
    return DOWNLOAD, {**fields, "passwords": "yes" if record["passwords"] else "no"}, {}, \
        "Approved. Your key signs it, then the file comes to this computer."


def lost(record):
    """(state, text) when the answer did not come after the yes."""
    if record["kind"] == "backup-download":
        return "failed", "The whole file did not arrive, so it was removed. Nothing changed on the server. You can try again."
    if record["kind"] == "backup-test":
        return "failed", ("The result did not come back. The real app was not touched. The test can still run: look at the "
                          "list of backups in some minutes.")
    if record["kind"] in TYPED:
        return "uncertain", ("The connection broke after your approval. The server goes on, and it can still give the app its own "
                             "data back. What the app saved since the restore then stays on the server for 7 days, in a folder "
                             ".siteworthy-restore-… beside its data. Look at the app, and at the list of backups in an hour.")
    if record["kind"] == "update-app":
        return "uncertain", ("The connection broke after your approval. The update can still run on the server, and it can "
                             "still put the old version back. Look at the list of app updates in an hour.")
    return "uncertain", "The connection broke after your approval. Look at the server before you try again."


def finish(record, state, text, **more):
    record.update(state=state, text=text, ended_at=stamp(now()), **more)
    save(record)


def carry_out(record, yes, child, into=None):
    """Ask, sign, send and keep the result. gate.run checks the chain, the key and the receipt."""
    lines = []
    name, fields, documents, running = call_of(record)

    def answer(name, host):
        # The gate that the plan was made with, and an approval that is still in time.
        if host != record["host"] or not yes() or not not_expired(record):
            return False
        record.update(state="running", text=running, started_at=stamp(now()))
        save(record)
        return True

    try:
        code = gate.run(name, prepared=(fields, documents), yes=answer, say=lines.append, child=child, strict=True,
                        drafter=record.get("drafter"), at=record["host"], into=into)
    except gate.NotSent as problem:
        return finish(record, "declined", f"Nothing was sent. {problem}")
    except (gate.Failed, gate.summary.Refused, gate.Broken, OSError) as problem:
        if record["state"] != "running":
            return finish(record, "failed", f"Nothing was sent. {changes.explain(problem)}")
        return finish(record, *lost(record))
    if record["state"] != "running":
        if not not_expired(record):
            return finish(record, "expired", "This plan ended before you approved it. Nothing was sent.")
        return finish(record, "declined", "You did not approve it. Nothing was sent.")
    if record["kind"] == "update-packages":
        return settle(record, code, lines)
    ours = [line for line in lines if not line.startswith("  | ")]
    receipt = next((line for line in ours if line.startswith("Receipt: ")), None)
    if code == 3 and ours and ours[-1].startswith("Refused by the gate"):
        return finish(record, "failed", ours[-1])
    if record["kind"] == "backup-test":
        return settle_test(record, lines, receipt)
    if record["kind"] == "update-app":
        return settle_update(record, code, lines, receipt)
    if record["kind"] in TYPED:
        return settle_restore(record, code, lines, receipt)
    settle_download(record, lines, receipt, into)


STORE = "The server could not read the backup from your storage."
SETTINGS = "The server can't use its own settings for your storage."
# What the server said about a backup that it could not use.
NO_BACKUP = (("refused: busy", "The nightly backup, a test or a download runs on the server now. Try again later."),
             ("refused: changed", "The app has a newer backup now. Read the list again."),
             ("disk-space", "The server has too little free disk space for it."),
             ("refused: selection", "The server's storage settings are not the ones that its gate was installed with."),
             ("uncertain: ", "A part of an earlier test's copy may be left on the server. A person has to look at it."),
             ("could not be removed", "The server could not remove its own decrypted copy. A person has to look at it."),
             ("could not be read from the store", STORE),
             *((f"refused: {why}", STORE) for why in ("store-refused", "store-reply", "redirect", "listing-limit")),
             *((f"refused: {why}", SETTINGS) for why in ("credential", "endpoint")),
             ("refused: ", "The backup in your storage is not whole, or can't be opened."))


def no_backup(lines):
    said = "\n".join(line for line in lines if line.startswith("  | siteworthy: "))
    return next((text for part, text in NO_BACKUP if part in said), "")


# Why the server never got to the test. This says nothing about the backup.
NOT_TESTED = {**dict.fromkeys(("recover-io", "recover-store-refused", "recover-store-reply", "recover-redirect", "recover-listing-limit"), STORE),
              **dict.fromkeys(("recover-credential", "recover-endpoint", "recover-selection"), SETTINGS),
              "recover-output-parent": "The server could not write in its work folder.",
              "disk-space": "The server has too little free disk space for it.",
              "test-id": "The server could not start it.", "interrupted": "It was stopped before it was done."}


# The change ran and said how it ended, but the gate's record was not read or did not check.
NO_RECEIPT = " The server's record of it could not be checked, so there is no receipt."


def settle_test(record, lines, receipt):
    result = None
    for line in lines:
        if line.startswith("  | {"):
            with contextlib.suppress(ValueError):
                value = json.loads(line[4:])
                if isinstance(value, dict) and value.get("version") == "app-backup-test-v1":
                    result = value
    if result is None:
        why = no_backup(lines)
        return finish(record, *(("failed", f"No test ran. {why}") if why else lost(record)), receipt=receipt)
    reason = gate.plain(str(result.get("reason", "")))[:60]
    app = record["backup"]["app"]
    note = "" if receipt else NO_RECEIPT
    if result["state"] == "passed":
        return finish(record, "done", f"Passed. The backup of {app} was restored and it works. The copy is removed.{note}",
                      receipt=receipt)
    if result["state"] == "unverified":
        return finish(record, "done", f"The backup of {app} was restored and it started, but there is nothing to compare it "
                      f"with ({reason}). So this is not a proof.{note}", receipt=receipt)
    if result["state"] == "failed" and reason in NOT_TESTED:
        return finish(record, "failed", f"The backup was not tested. {NOT_TESTED[reason]} You can try again.{note}", receipt=receipt)
    if result["state"] == "failed":
        return finish(record, "failed", f"The backup of {app} did not pass ({reason}). The real app was not touched. Ask "
                      f"Figaro what this means.{note}", receipt=receipt)
    finish(record, "uncertain", "A part of the test's copy may be left on the server. The real app was not touched. A person "
           f"has to look at it.{note}", receipt=receipt)


# Why the server did not update an app. The first ones did nothing at all.
NOT_UPDATED = {
    "stopped": "The off switch is set on this server.",
    "busy": "The nightly backup, a test or another update runs on the server now. Try again later.",
    "changed": "The app or its newer version has changed since you approved. Read the list again.",
    "dokploy-key": "The server can't use its update-only key of Dokploy.",
    "not-in-dokploy": "Dokploy does not have this app any more.",
    "download": "The server could not download the new version.",
    "interrupted": "It was stopped before it changed anything.",
    "no-trial-interrupted": "It was stopped before its trial on a copy was done.",
    "update-earlier-update": "An earlier update of this app has no clear end. A person has to look at it.",
    "update-not-deployed": "Someone changed this app's version in Dokploy and did not deploy it yet. Deploy it or undo it there first.",
    "update-changed": "The running image changed during the update check. Read the list again before approving an update.",
    "update-no-way-back": "There would be no way back to the version that runs now.",
    "update-same-image": "The newer version is the same as the one that runs.",
    "no-trial-disk-space": "The server has too little free disk space for its trial on a copy.",
    "backup-not-stored": "The new backup did not reach your storage.",
    "earlier-capture": "A backup that was cut off has to be cleared first. A person has to look at it.",
    "earlier-trial": "A part of an earlier copy is left on the server. A person has to look at it.",
    "earlier-restore": "An earlier restore of this app has no clear end. A person has to look at it.",
}
# Why the server did not restore an app. It was not touched.
NOT_RESTORED = {
    **{k: NOT_UPDATED[k] for k in ("stopped", "interrupted", "earlier-trial", "earlier-restore")},
    "busy": "The nightly backup, a test, an update or another restore runs on the server now. Try again later.",
    "changed": "The app has a newer backup now, or it was started again in the meantime. Read the list again.",
    "earlier-update": NOT_UPDATED["update-earlier-update"],
    "database-elsewhere": "Its settings name a database outside the app, such as one at Neon. The backup does not have that data.",
    "disk-space": "The server has too little free disk space: it keeps the old data beside the new.",
    "shared-data": "It shares its data with another app.",
    "own-disk": "A part of its data is a disk of its own, so the old data can't be put aside there.",
    "new-data-place": "The app has a place for data now that the backup does not have.",
    "service-missing": "The backup has a part that the app does not have any more, or that is not running.",
    "not-here": "The app does not run on this server now.",
    "nothing-to-restore": "The backup has no data of this app.",
    "time-limit": "It took too long to prepare the data.",
    "old-data-missing": "The data from before the restore is not on the server any more.",
    **{k: "The app keeps its data in other places now." for k in ("data-moved", "nested-data")},
}


def on_server(result, command, rest):
    """A command for a person to copy. Only a plain path that the server named goes in it."""
    folder = str(result.get("work_dir", ""))
    known = WORK_FOLDER.fullmatch(folder) is not None
    return (f"run this on the server now{'' if known else ', with the folder of the app backups'}: "
            f"sudo siteworthy {command} --work-dir {folder if known else 'FOLDER'} {rest}")


def settle_restore(record, code, lines, receipt):
    result, undo = None, record["kind"] == "restore-undo"
    for line in lines:
        if line.startswith("  | {"):
            with contextlib.suppress(ValueError):
                value = json.loads(line[4:])
                if isinstance(value, dict) and value.get("version") == ("app-backup-undo-v1" if undo else "app-backup-restore-v1"):
                    result = value
    if result is None:
        return finish(record, *lost(record), receipt=receipt)
    app, note = record["backup"]["app"], "" if receipt else NO_RECEIPT
    reason, trial = gate.plain(str(result.get("reason", "")))[:80], str(result.get("trial", ""))
    until = local(str(result.get("keep_until", "")))
    if result["state"] == "restored" and code == 0 and not undo:
        return finish(record, "done", f"{app} runs with its data of {local(record['backup']['at'])}, and it passed its checks. You can undo "
                      f"this until {until}: the list of backups has it.{note}", receipt=receipt)
    if result["state"] == "undone" and code == 0 and undo:
        return finish(record, "done", f"{app} has the data from before the restore again, and it passed its checks.{note}", receipt=receipt)
    problem = gate.plain(str(result.get("return_problem", "")))[:80]
    put = str(result.get("restore_id", ""))
    folder = f".siteworthy-restore-{put if RESTORE_ID.fullmatch(put) else '…'}"
    if result["state"] == "undone" and problem and undo:
        return finish(record, "uncertain", f"{app} has the data from before the restore again, but something is still wrong with it "
                      f"({problem}). It may be DOWN. A person has to look at it now.{note}", receipt=receipt)
    if result["state"] == "returned":
        return finish(record, "returned", f"{app} did not work with the backup's data ({reason}), so it has its own data back. "
                      + (f"Look at the app now: something is still wrong with it ({problem})." if problem else
                         "That data is as it was when the restore stopped the app.")
                      + f" What the app saved after that stays on the server for 7 days, in the folder {folder} beside its data.{note}",
                      receipt=receipt)
    if result["state"] == "refused" and reason == "trial" and TRIAL_END.fullmatch(trial):
        what = (f"The backup did not pass its test on a copy ({trial.replace(':', ', ')})." if trial.startswith("failed") else
                f"The backup started on a copy, but there was nothing to compare it with ({trial.split(':')[1]}), so that proves nothing.")
        return finish(record, "failed", f"{app} was not touched. {what} "
                      f"You can restore it without the test: that is a new approval.{note}", receipt=receipt, trial=trial)
    if result["state"] == "refused" and reason in ("trial-copy-left", "not-removed"):
        return finish(record, "uncertain", f"{app} was not touched, but a part of a copy may be left on the server. A person has to look "
                      f"at it.{note}", receipt=receipt)
    if result["state"] == "refused":
        why = NOT_RESTORED.get(reason) or NOT_TESTED.get(reason) or f"The server says: {reason}."
        return finish(record, "failed", f"{app} was not touched. {why}{note}", receipt=receipt)
    command = on_server(result, "app-backup-undo", f"--app {app} --restore-id {put}") if RESTORE_ID.fullmatch(put) else ""
    finish(record, "uncertain", f"The server can't say how it ended for {app} ({reason}), and the app may be DOWN. A person has to look at "
           f"it now. Its data from before the restore is still on the server. To give it back, {command or 'ask Figaro.'} "
           f"If that says changed, the server gave it back already, and what the app saved since the restore is in {folder} "
           f"beside its data.{note}",
           receipt=receipt)


def settle_update(record, code, lines, receipt):
    result = None
    for line in lines:
        if line.startswith("  | {"):
            with contextlib.suppress(ValueError):
                value = json.loads(line[4:])
                if isinstance(value, dict) and value.get("version") == "app-image-update-v1":
                    result = value
    if result is None:
        return finish(record, *lost(record), receipt=receipt)
    app, note = record["offer"]["app"], "" if receipt else NO_RECEIPT
    reason = gate.plain(str(result.get("reason", "")))[:80]
    trial = str(result.get("trial", ""))
    kept = " There is a new backup of it." if result.get("backup") else ""
    if result["state"] == "updated" and code == 0:
        despite = " The trial had not passed, and you chose to go on." if record["despite"] != "none" and trial != "passed" else ""
        return finish(record, "done", f"{app} runs the new version, and it passed its checks.{despite}{kept}{note}", receipt=receipt)
    if result["state"] == "returned":
        return finish(record, "returned", f"{app} got worse with the new version ({reason}), so the old version is back. The app's "
                      f"data stayed as it was then.{kept}{note}", receipt=receipt)
    if result["state"] == "stopped" and reason == "trial" and TRIAL_END.fullmatch(trial):
        return finish(record, "failed", f"{app} was not updated. The new version did not pass its trial on a copy "
                      f"({trial.replace(':', ', ')}).{kept} You can update it anyway: that is a new approval.{note}",
                      receipt=receipt, trial=trial)
    if result["state"] == "stopped" and reason == "trial-copy-left":
        return finish(record, "uncertain", f"{app} was not updated, but a part of its trial copy may be left on the server. A "
                      f"person has to look at it.{note}", receipt=receipt)
    if result["state"] in ("refused", "stopped"):
        never = f"Its trial on a copy did not get as far as starting the new version ({reason[9:]})." if reason.startswith("no-trial-") else ""
        why = NOT_UPDATED.get(reason) or never or (SETTINGS if reason in ("selection", "store-selection", "store-credential", "store-endpoint")
                                          else STORE if reason.startswith("store-") else f"The server says: {reason}.")
        return finish(record, "failed", f"{app} was not updated. {why}{kept}{note}", receipt=receipt)
    if reason == "still-paused":
        return finish(record, "uncertain", f"{app} was not updated, and it may be DOWN: the server paused it for the backup and could not "
                      f"start it again. To start it, {on_server(result, 'app-backup-night', '--resume-only')}{note}", receipt=receipt)
    finish(record, "uncertain", f"The server can't say how the update of {app} ended ({reason}). A person has to look at the app "
           f"now.{kept}{note}", receipt=receipt)


def settle_download(record, lines, receipt, into):
    sent = next((match for match in map(SENT.fullmatch, lines) if match), None)
    why = no_backup(lines)
    if sent is None:
        return finish(record, *(("failed", f"Nothing was downloaded. {why}") if why else lost(record)), receipt=receipt)
    into.flush()
    os.fsync(into.fileno())
    into.seek(0)
    digest, total = hashlib.sha256(), 0
    for block in iter(lambda: into.read(1 << 20), b""):
        digest.update(block)
        total += len(block)
    if (str(total), digest.hexdigest()) != sent.groups():
        return finish(record, *lost(record), receipt=receipt)
    os.rename(record["file"] + ".part", record["file"])
    # The file is whole. What can still be wrong is on the server.
    note = (f" {why}" if why else "") + ("" if receipt else NO_RECEIPT)
    finish(record, "done", f"Saved as {record['file']} ({size(total)}). It is not encrypted. Keep it private, and delete it "
           f"when you are done.{note}", receipt=receipt)


@contextlib.contextmanager
def arriving(record):
    """The open file for a download, before the person is asked, so that the window can name it."""
    if record["kind"] != "backup-download":
        yield None
        return
    backup = record["backup"]
    handle, part = landing(f"{backup['app']}-{backup['at'].replace(':', '').replace('-', '')}-{record['plan_id'][4:10]}.tar.gz")
    with handle:
        record["file"] = str(part)[:-len(".part")]
        save(record)
        try:
            yield handle
        finally:
            drop(record)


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
    with arriving(record) as into, changes.key_window() as child:
        command = window(record)
        carry_out(record, lambda: command is not None and says_yes(command), child, into)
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
        with arriving(record) as into:
            print(words(record) + "\n", flush=True)
            record.update(state="waiting-for-you", text="Answer in your terminal.")
            save(record)
            carry_out(record, lambda: gate.ask(call_of(record)[0], record["host"], *(
                [record["backup"]["app"]] if record["kind"] in TYPED else [])), {}, into)
        print(record["text"])
        return {"done": 0, "uncertain": 4}.get(record["state"], 3)
    finally:
        os.close(turn)


# --- The state ------------------------------------------------------------------------

def public(record):
    return {"version": "siteworthy-action-status-v1", **{k: record[k] for k in (
        "plan_id", "kind", "server", "title", "state", "text", "started_at", "ended_at", "receipt", "needs_restart",
        "old_files")}, "file": record.get("file") if record["state"] == "done" else None, "trial": record.get("trial")}


def status(plan_id):
    record = load(plan_id)
    if record["state"] in OPEN or record["state"] == "planned" and not not_expired(record):
        turn = take_turn()
        if turn is not None:  # nobody works on it, so read again what was last written
            try:
                record = load(plan_id)
                if record["state"] in OPEN:
                    drop(record)
                if record["state"] == "running" and record["kind"] != "update-packages":
                    finish(record, *lost(record))
                elif record["state"] == "running":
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
    if value["version"] == "siteworthy-backups-v1":
        return "\n".join([f"Last stored backup of {count(len(value['backups']), 'app')} on {value['server']}:"] + [
            f"{b['app']}  {b['at']}  {size(b['bytes'])}  last restore test: {b['last_test']}  {b['id']}"
            + (f"  {b['copy_note']}" if b["copy_note"] else "") for b in value["backups"]])
    if value["version"] == "siteworthy-app-updates-v1":
        rows = [r for r in value["services"] if r["state"] == "newer"]
        rest = sum(r["state"] == "unknown" for r in value["services"])
        return "\n".join([f"{count(len(rows), 'app service')} on {value['server']} can be updated:"] + [
            f"{r['app']}  {r['service']}  {r['from']} -> {r['to']}  made: {r['made_at'] or 'not known'}"
            + ("  RETURNED BEFORE" if r["returned_before"] else "") for r in rows]
            + ([f"Not known for {count(rest, 'more service')}: " + "; ".join(sorted({r['text'] for r in value['services']
                                                                                     if r['text']}))] if rest else []))
    if "state" in value:
        return f"{value['title']}: {value['state']}. {value['text']}".strip()
    said = " ".join([value["touches"], *(o["text"] for o in value["overrides"])])
    return (f"{value['title']}: possible. {said} Nothing was changed. action_start opens the approval window; "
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
            elif record["state"] == "running" and record["kind"] != "update-packages":
                finish(record, *lost(record))
            elif record["state"] == "running":
                finish(record, "uncertain", "Siteworthy stopped on this computer after your approval. Look at the server "
                       "before you try again.")
            return 1
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
