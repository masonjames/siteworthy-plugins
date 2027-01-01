"""Put one site in care on a Club server, one approved step at a time.

  siteworthy-gate care <site> --export <private directory> --url https://<host>
      [--source-url <url>] [--table-prefix <prefix>] [--carry NAME,NAME] [--www] [--backup-at HH:MM]
  siteworthy-gate care <site>            go on with the next step
  siteworthy-gate care <site> --status   show what is done; reads only

It reads what the server already has with the reader key, fills in the next
step's request, and sends it as `siteworthy-gate run` does: with the person's
own yes and signature, and a receipt. The server's records are the only
progress it trusts, so it can stop and go on at any point. It keeps the site's
choices in ~/.config/siteworthy/care-<site>.json. See docs/club-care.md.
"""

import argparse
import hashlib
import ipaddress
import json
import os
import re
import secrets
import shlex
import socket
import stat
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path

RECORDS = "care-records"
FACTS_VERSION = "siteworthy-first-site-v1"
SITE = re.compile(r"[a-z][a-z0-9-]{1,38}[a-z0-9]")
HOST = re.compile(r"(?=.{4,253}\Z)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]([a-z0-9-]{0,61}[a-z0-9])")
SOURCE_URL = re.compile(r"https?://[A-Za-z0-9.-]+(:[0-9]{1,5})?(/[A-Za-z0-9._~/-]*)?")
PREFIX = re.compile(r"[A-Za-z0-9_]{1,48}")
CONSTANT = re.compile(r"[A-Z_][A-Z0-9_]{0,63}")
# The copy never answers at this address: rehearsals have no public route.
REHEARSAL_URL = "https://rehearsal.invalid"
LIMITS = {"memory_mib": 512, "cpus": 1, "pids": 128}
BACKUP_AT = "07:30"
RETEST_DAYS = 35
RENEW_DAYS = 30
# The plugin's bin directory is not on the person's own PATH, so name the file.
COMMAND = f"sh {shlex.quote(str(Path(__file__).resolve().parents[1] / 'scripts' / 'siteworthy-gate'))} care"
STORE_COMMAND = "curl -fsSL https://siteworthy.dev/server.sh | sudo sh -s -- --backup-store"


def compact(value):
    """Go's json.Marshal of a struct: the given order, compact, <, > and & escaped."""
    text = json.dumps(value, separators=(",", ":"), ensure_ascii=False)
    for raw, escaped in (("<", "\\u003c"), (">", "\\u003e"), ("&", "\\u0026")):
        text = text.replace(raw, escaped)
    return text


def moment(text):
    try:
        return datetime.fromisoformat(re.sub(r"\.[0-9]+", "", text).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None


def day(text):
    at = moment(text)
    return at.astimezone().strftime("%B %d, %Y at %H:%M %Z") if at else "an unknown time"


# --- The export ----------------------------------------------------------------

def read_export(gate, directory):
    """Hash both files once, and read from the dump what the request needs."""
    out = {}
    tables, urls, version = set(), {}, None
    for name in ("dump.sql", "files.tar"):
        file = Path(directory) / name
        try:
            info = os.lstat(file)
            if not stat.S_ISREG(info.st_mode) or info.st_size == 0:
                raise gate.Failed(f"{name} in the export directory is not a file with content")
            digest, tail = hashlib.sha256(), b""
            with open(file, "rb") as source:
                while chunk := source.read(1 << 20):
                    digest.update(chunk)
                    if name != "dump.sql":
                        continue
                    window = tail + chunk
                    tables.update(m.group(1).decode() for m in
                                  re.finditer(rb"CREATE TABLE (?:IF NOT EXISTS )?[`\"]([A-Za-z0-9_]{1,64})[`\"]", window))
                    for m in re.finditer(rb"\([0-9]+, ?'(siteurl|home)', ?'([^'\\]{1,500})'", window):
                        urls.setdefault(m.group(1).decode(), set()).add(m.group(2).decode("utf-8", errors="replace"))
                    found = version is None and re.search(rb"-- Server version[ \t]+([!-~]{1,100})\r?\n", window)
                    if found:
                        version = found.group(1).decode()
                    tail = window[-1024:]
        except OSError:
            raise gate.Failed("the export directory must hold dump.sql and files.tar, and you must be able to read "
                              "both") from None
        out["dump" if name == "dump.sql" else "files"] = {"sha256": digest.hexdigest(), "bytes": info.st_size}
    prefixes = [t[:-len("options")] for t in tables if t.endswith("options")
                and {t[:-len("options")] + part for part in ("posts", "users")} <= tables]
    out["table_prefix"] = prefixes[0] if len(prefixes) == 1 else None
    address = urls.get("home") or urls.get("siteurl") or set()
    out["source_url"] = next(iter(address)).rstrip("/") if len(address) == 1 else None
    out["source_database"] = version or "not recorded"
    return out


# --- What the person chose -------------------------------------------------------

def facts_name(site):
    return f"care-{site}.json"


def load_facts(gate, site, values):
    raw = gate.read_private(facts_name(site), 1 << 17)
    if raw is None:
        return None
    try:
        facts = json.loads(raw)
    except ValueError:
        facts = None
    if not isinstance(facts, dict) or facts.get("version") != FACTS_VERSION or facts.get("site") != site:
        raise gate.Failed(f"~/.config/siteworthy/{facts_name(site)} is not one this plugin wrote")
    if facts["server"] != gate.server_id(values):
        raise gate.Failed(f"{site} was started for another server than the one this computer is set up for")
    return facts


def save_facts(gate, facts):
    gate.write_private(facts_name(facts["site"]), json.dumps(facts, indent=1).encode())


def new_facts(gate, options, values):
    if not options.export or not options.url:
        raise gate.Failed(f"to start with {options.site}, give --export <private directory> and --url https://<host>")
    print("Reading the export. A large one takes a few minutes.", flush=True)
    facts = {"version": FACTS_VERSION, "site": options.site, "server": gate.server_id(values),
             "export": os.path.abspath(options.export), "source_php": "not recorded", "carry": [], "www": False,
             "backup_at": BACKUP_AT, "keep_selection": None}
    facts.update(read_export(gate, options.export))
    return facts


def choose(gate, facts, options, kept):
    """Apply this run's options to the facts. What a kept site was made from is fixed."""
    before = dict(facts)
    if options.export and os.path.abspath(options.export) != facts["export"]:
        raise gate.Failed(f"{facts['site']} was started with the export in {facts['export']}. Use another site name "
                          "for another export")
    if options.url:
        host = options.url[len("https://"):] if options.url.startswith("https://") else ""
        if not HOST.fullmatch(host):
            raise gate.Failed("--url is https:// and the site's host name in lowercase, without a path")
        facts["url"] = options.url
    if options.source_url:
        facts["source_url"] = options.source_url.rstrip("/")
    if options.table_prefix:
        facts["table_prefix"] = options.table_prefix
    if options.carry:
        names = sorted(set(options.carry.split(",")))
        if not all(CONSTANT.fullmatch(name) for name in names) or len(names) > 64:
            raise gate.Failed("--carry is wp-config.php constant names with commas between them")
        facts["carry"] = names
    facts["www"] = facts["www"] or bool(options.www)
    if kept and facts != before:
        raise gate.Failed(f"{facts['site']} is already on the server, so its address and settings are fixed. To go on "
                          "with it, run the command without its options. To change them, start again with another site name")
    if options.backup_at:
        hours = re.fullmatch(r"([01][0-9]|2[0-3]):([0-5][0-9])", options.backup_at)
        if not hours or not 30 <= int(hours.group(1)) * 60 + int(hours.group(2)) <= 22 * 60:
            raise gate.Failed("--backup-at is a UTC time from 00:30 to 22:00, such as 07:30")
        facts["backup_at"] = options.backup_at
    if not facts["source_url"] or not SOURCE_URL.fullmatch(facts["source_url"]):
        raise gate.Failed("the dump does not show one address for the site; give it with --source-url <url>")
    if not facts["table_prefix"] or not PREFIX.fullmatch(facts["table_prefix"]):
        raise gate.Failed("the dump does not show one set of WordPress tables; give --table-prefix <prefix>. A "
                          "WordPress multisite network cannot be put in care yet")
    if facts["www"] and facts["url"].startswith("https://www."):
        raise gate.Failed("--www sends www.<host> to the address in --url, so --url must not start with www.")


# --- What the server has ----------------------------------------------------------

def printable(gate, value):
    """The server's records with every string on one line: they reach a terminal, a form and the chat."""
    if isinstance(value, dict):
        return {gate.plain(key): printable(gate, item) for key, item in value.items()}
    if isinstance(value, list):
        return [printable(gate, item) for item in value]
    return gate.plain(value) if isinstance(value, str) else value


def read_records(gate, values, *, guided=False):
    """The server's own record of images, imports, backups and restore tests."""
    records = read_once(gate, values)
    if records is not None:
        return records
    if not guided:
        raise gate.Failed("the status check was interrupted")
    print("The status check was interrupted. Checking again.", flush=True)
    try:
        records = read_once(gate, values)
        if records is None:
            raise gate.Failed("the second status check was interrupted")
        return records
    except gate.Failed as problem:
        raise gate.Failed(f"{problem}. Finished steps are saved. Run the same command again to continue.") from None


def read_once(gate, values):
    """Only an interrupted read may be retried. Never repeat an approved step."""
    try:
        result = subprocess.run(gate.ssh_argv(values, gate.READER_KEY, RECORDS, True), stdin=subprocess.DEVNULL,
                                capture_output=True, timeout=400)
    except subprocess.TimeoutExpired:
        return None
    except OSError:
        raise gate.Failed("could not read what the server has (no answer)") from None
    if result.returncode == 255:
        raise gate.Failed("could not reach the gate (host key not trusted, SSH refused, or the reader key expired)")
    answer = gate.gate_answer(result.stderr, RECORDS)
    # A gate timeout (or a killed child) has no child exit status. Exit 4
    # alone could instead mean a refusal or an unwritten audit record.
    if result.returncode == 4 and answer and answer[:2] == ("ran", -1):
        return None
    if answer and answer[0] == "refused":
        if answer[1] in ("command-not-named", "command-not-allowed"):
            raise gate.Failed("the server's Siteworthy is older than this plugin; update the server first")
        if answer[1] == "busy":
            raise gate.Failed("an approved step still runs on the server; wait some minutes, then run this command again")
        raise gate.Failed(f"the gate did not show what the server has ({answer[1]})")
    try:
        records = json.loads(result.stdout)
    except ValueError:
        records = None
    if result.returncode != 0 or not isinstance(records, dict) or records.get("version") != "siteworthy-club-records-v1":
        raise gate.Failed(f"the gate did not show what the server has (exit {result.returncode})")
    return printable(gate, records)


def site_of(records, site):
    empty = dict.fromkeys(("kept", "route", "https", "unroute", "backup", "restore"))
    return next((dict(empty, **s) for s in records["sites"] if s["site"] == site), dict(empty, site=site, export=False))


# --- The requests ------------------------------------------------------------------

def rehearsal_selection(facts, images):
    return {"version": "import-rehearsal-v1", "dump": facts["dump"], "files": facts["files"],
            "source_url": facts["source_url"], "rehearsal_url": REHEARSAL_URL, "table_prefix": facts["table_prefix"],
            "database_image": images["database"], "wordpress_image": images["wordpress"],
            "source_php": facts["source_php"], "source_database": facts["source_database"]}


def keep_selection(facts, images, rehearsal):
    selection = dict(rehearsal_selection(facts, images), version="import-keep-selection-v3", rehearsal_url=facts["url"],
                     site_id=facts["site"], rehearsal_outcome=rehearsal["path"],
                     rehearsal_outcome_sha256=rehearsal["sha256"])
    if facts["carry"]:
        selection["carry_constants"] = facts["carry"]
    selection["limits"] = {"wordpress": LIMITS, "database": LIMITS}
    if facts["www"]:
        selection["redirect_host"] = "www." + facts["url"][len("https://"):]
    return selection


def restore_selection(facts, capture):
    return {"version": "hosted-restore-selection-v1", "restore_id": "restore_" + secrets.token_hex(16),
            "capture_id": capture, "site_id": facts["site"], "rehearsal_url": REHEARSAL_URL,
            "source_php": facts["source_php"], "source_database": facts["source_database"]}


class Step:
    """The next thing to do. kind: run (ask, sign, send), wait (the person acts), stop, or done."""

    def __init__(self, kind, text, name=None, fields=None, documents=()):
        self.kind, self.text, self.name, self.fields, self.documents = kind, text, name, fields, documents


# getaddrinfo's answers for "no such record". 11004 is Windows' WSANO_DATA.
NO_RECORD = {getattr(socket, name) for name in ("EAI_NONAME", "EAI_NODATA", "EAI_ADDRFAMILY") if hasattr(socket, name)} | {11004}
# An IPv6-only network makes up AAAA answers from the A records: in one of these, or in a prefix of its own
# with the IPv4 address as the last 32 bits (RFC 6052). They are no records of the name.
TRANSLATED = tuple(map(ipaddress.ip_network, ("64:ff9b::/96", "64:ff9b:1::/48")))


def addresses(host):
    """Every A and AAAA address of host, or None when a lookup got no answer.

    Each family is asked for by name: on a network without IPv6, one question for
    both can leave out an AAAA record that Let's Encrypt would use."""
    found = set()
    for family in (socket.AF_INET, socket.AF_INET6):
        try:
            found |= {info[4][0] for info in socket.getaddrinfo(host, 443, family, socket.SOCK_STREAM)}
        except UnicodeError:
            return None
        except OSError as problem:
            if problem.errno not in NO_RECORD:
                return None
    found = {a: ipaddress.ip_address(a.partition("%")[0]) for a in found}
    v4 = {ip.packed for ip in found.values() if ip.version == 4}
    return {a for a, ip in found.items() if ip.version == 4
            or not any(ip in net for net in TRANSLATED) and ip.packed[-4:] not in v4}


def why(record):
    return record.get("reason") or record["state"]


def spent(step, record, site):
    reason = f" ({record['reason']})" if record.get("reason") else ""
    return Step("stop", f"The {step} step for {site} did not finish: {record['state']}{reason}. The server does not repeat "
                f"it for the same copy. Read the output of that step, fix what it names, and start again with another "
                "site name. If it is not clear, ask in the members' channel before you change anything.")


def backup_time(record, now):
    # Match the care reader's one-minute allowance for a backup finishing during the read.
    at = moment(record.get("finished_at"))
    if at and at.tzinfo and at.year > 1 and at <= now + timedelta(minutes=1):
        return min(at, now)


def backup_result(backup, now):
    """Keep a previous success visible, even when the newest attempt needs checking."""
    good, last = backup.get("last_good"), backup.get("last")
    if good is None and last is None:
        return None, None
    at = backup_time(good, now) if good and good.get("state") == "complete" else None
    state = last.get("state") if last else None
    if state in ("refused", "incomplete", "failed") or (state == "complete" and at):
        return at, None
    if state in ("pending", "reserved"):
        pause = ("The latest backup has no recorded result yet. Wait a few minutes, then check the status again. "
                 "If it stays unfinished, ask in the members' channel before trying again.")
    else:
        pause = ("The server could not confirm the latest backup result. Ask the person who manages the server "
                 "to check the backup records before starting another backup or restore test.")
    if at:
        pause += f" The last confirmed backup was on {day(at.isoformat())}."
    return at, pause


def restore_pause(restore):
    if restore and restore["state"] == "not-finished":
        return ("The latest restore test has no recorded result yet. Wait a few minutes, then check the status again. "
                "If it stays unfinished, ask in the members' channel before starting another test.")
    if restore and restore["state"] not in ("complete", "incomplete", "refused", "failed"):
        return ("The server could not confirm the latest restore result. Ask the person who manages the server to "
                "check the restore records before starting another test.")


def restore_test(facts, site, good, before):
    return Step("run", "Test the backup: rebuild the site from it in private, check it, then remove the test copy." + before,
                "restore-test", {"site": site, "occurrence": good["occurrence"], "capture": good["capture_id"],
                                 "capture_sha256": good["capture_sha256"],
                                 "selection": compact(restore_selection(facts, good["capture_id"]))}, ("selection",))


def next_step(facts, records, server):
    """The first step the server's records do not show as done."""
    site, name, now = site_of(records, facts["site"]), facts["site"], moment(records["at"])
    host = facts["url"][len("https://"):]
    base = {"site": name}
    if site["kept"] is None:
        images = records["images"]
        if images is None:
            return Step("run", "Prepare WordPress and MariaDB on the server, from their official images. No site changes.",
                        "site-images", base)
        if not site["export"]:
            return Step("run", f"Copy the export from {facts['export']} to the server. Your current site does not change.",
                        "export-upload")
        # Only a rehearsal of exactly these inputs, addresses and images counts.
        rehearsal = compact(rehearsal_selection(facts, images))
        mine = [r for r in records["rehearsals"]
                if r["selection_sha256"] == hashlib.sha256(rehearsal.encode()).hexdigest()]
        passed = next((r for r in mine if r["state"] == "complete"), None)
        if passed is None:
            before = f" The last rehearsal did not pass ({why(mine[0])})." if mine else ""
            return Step("run", "Rehearse the move: build a private copy, compare it with the export, then remove it."
                        + before, "rehearse", dict(base, selection=rehearsal), ("selection",))
        return Step("run", f"Keep a copy of the site on the server for {facts['url']}. It has no public address yet.\n"
                    "The rehearsal listed the wp-config.php settings that the copy does not have. If the site needs one, "
                    f"cancel and run `{COMMAND} {name} --carry NAME` first.\n"
                    + (f"It carries {', '.join(facts['carry'])}." if facts["carry"] else "It carries none now."),
                    "keep", dict(base, selection=compact(keep_selection(facts, images, passed))), ("selection",))
    if site["kept"]["state"] != "kept":
        return spent("keep", site["kept"], name)
    if site["unroute"] is not None:
        if site["unroute"]["state"] != "unrouted":
            return spent("unroute", site["unroute"], name)
        return Step("stop", f"{name} was taken off its public address. Its copy and backups are still on the server. To "
                    "publish again, start with another site name.")
    selection = facts["keep_selection"]
    if selection is None or hashlib.sha256(selection.encode()).hexdigest() != site["kept"]["selection_sha256"]:
        return Step("stop", f"{name} was put on the server from another computer. Go on there: it has the exact settings "
                    f"that the next steps need (~/.config/siteworthy/{facts_name(name)}).")
    record = dict(base, record_sha256=site["kept"]["sha256"])
    if site["route"] is None:
        return Step("run", f"Give the copy the public name {host} on this server. Visitors still go where the name's DNS "
                    "points.", "route", dict(record, selection=selection), ("selection",))
    if site["route"]["state"] != "routed":
        return spent("route", site["route"], name)
    if site["https"] is None:
        names = [host] + (["www." + host] if facts["www"] else [])
        found = {n: addresses(n) for n in names}
        unknown = [n for n in names if found[n] is None]
        if unknown:
            return Step("wait", f"The DNS records of {' and '.join(unknown)} could not be read from this computer, and the "
                        "server tries HTTPS once. Check your connection, then run this command again.")
        away = [n for n in names if found[n] != {server}]
        if away:
            # Let's Encrypt may use any of them, IPv6 first, and the server tries once.
            others = [f"{n} also has {', '.join(sorted(found[n] - {server}))}. Remove that record first." for n in away
                      if server in found[n]]
            return Step("wait", "\n".join(others) + "\n" * bool(others) + f"Point {' and '.join(away)} to this server: "
                        f"an A record with the value {server}, without a proxy in front, and no AAAA record.\n"
                        "The copy holds what the export held. Posts, orders and other changes made on the current site after the export are not in it. Your current site stays "
                        "where it is: to go back, set the old DNS value again.\nThen run this command again. A DNS change can take some "
                        "time to show.")
        return Step("run", f"Turn on HTTPS for {host} with a certificate from Let's Encrypt.", "https", record)
    if site["https"]["state"] != "secured":
        if site["https"]["state"] != "incomplete":
            return spent("https", site["https"], name)
        return Step("run", f"HTTPS did not turn on ({why(site['https'])}), and the server does not repeat that step for the "
                    "same copy. To try again, first take the public name off this copy. The copy itself stays.", "unroute", record)
    backup = site["backup"]
    if backup is None:
        if records["store"] is None:
            return Step("wait", "Tell the server where backups go. In your own terminal on the server, run:\n"
                        f"  {STORE_COMMAND}\nIt asks for your bucket and its storage key, and gives you the backup key to "
                        "save. Type them there only, never in chat. Then run this command again here.")
        return Step("run", f"Turn on a nightly backup of {name} at {facts['backup_at']} UTC, to your bucket "
                    f"{records['store']['bucket']} at {records['store']['endpoint']}. "
                    "The site pauses for a short time during each backup.", "backup-setup",
                    dict(record, selection=selection, store_sha256=records["store"]["selection_sha256"],
                         key_id=records["store"]["key_id"], start=facts["backup_at"]), ("selection",))
    if not backup["timer_on"]:
        unit = f"/etc/siteworthy/hosted/{name}/siteworthy-hosted-cycle-{name}"
        return Step("wait", "The nightly backup is set up, but its timer is not on. In your own terminal on the server, run as "
                    f"root:\n  systemctl link {unit}.service\n  systemctl enable --now {unit}.timer\nThen run this command again.")
    renew = dict(base, plan_sha256=backup["plan_sha256"])
    if moment(backup["expires_at"]) - now < timedelta(days=RENEW_DAYS):
        return Step("run", f"Renew the nightly backup for 90 days. It ends on {day(backup['expires_at'])}.", "backup-renew", renew)
    good_at, pause = backup_result(backup, now)
    if pause:
        return Step("wait", pause)
    last = backup["last"]
    if good_at is None or backup["last_good"].get("local_copy_unavailable"):
        before = "" if last is None else f" The last one did not finish ({why(last)})."
        if good_at:
            before += (f" The last confirmed backup was on {day(good_at.isoformat())}. "
                       "The server could not confirm a local copy for a restore test.")
        if last and why(last).startswith("upload"):
            before += f" Check the bucket and its storage key; to enter a new key, run on the server:\n  {STORE_COMMAND}"
        return Step("run", f"Back up {name} now: copy it, seal it, send it to your bucket and read it back." + before, "backup", base)
    restore = site["restore"]
    if pause := restore_pause(restore):
        return Step("wait", pause)
    tested = restore and restore["state"] == "complete" and moment(restore["finished_at"])
    if not tested or now - tested > timedelta(days=RETEST_DAYS):
        before = "" if not restore else (f" The last test was on {day(restore['finished_at'])}." if tested else
                                         f" The last test did not pass ({why(restore)}).")
        return restore_test(facts, name, backup["last_good"], before)
    text = [f"{name} is in care at {facts['url']}.", f"Last good backup: {day(good_at.isoformat())}, saved to your bucket and read back.",
            f"Restore test: passed on {day(restore['finished_at'])}, using the local copy available at the time.",
            f"The nightly backup is set until {day(backup['expires_at'])}. Run this command again in the month before that to "
            "renew it, and about once a month to test a backup."]
    if last["state"] != "complete":
        at = backup_time(last, now)
        when = f", {day(at.isoformat())}" if at else ""
        text.append(f"Needs a look: the newest backup did not finish ({why(last)}{when}).")
    elif now - good_at > timedelta(hours=36):
        text.append("Needs a look: there is no good backup from the last night.")
    return Step("done", "\n".join(text))


def offer(name, site, facts, records, server):
    """The change `name` for one site now: a Step to send, or the reason it is not possible.

    facts is what this computer chose for the site, or None. Then only the
    changes that need no choices are possible."""
    has, step = site_of(records, site), None
    if facts is not None:
        step = next_step(facts, records, server)
        if step.kind == "run" and step.name == name:
            return step
    backup, base = has["backup"], {"site": site}
    routed = has["route"] is not None and has["route"]["state"] == "routed"
    if name in ("backup", "backup-renew", "restore-test") and backup is None:
        return "The nightly backup is not set up yet."
    if name == "backup-renew":
        return Step("run", f"Renew the nightly backup for 90 days. It ends on {day(backup['expires_at'])}.", name,
                    dict(base, plan_sha256=backup["plan_sha256"]))
    if name in ("backup", "restore-test"):
        good_at, pause = backup_result(backup, moment(records["at"]))
        if pause:
            return pause
        if name == "backup":
            return Step("run", f"Back up {site} now: copy it, seal it, send it to your bucket and read it back.", name, base)
        if pause := restore_pause(has["restore"]):
            return pause
        if good_at is None:
            return "There is no complete backup to test yet."
        if backup["last_good"].get("local_copy_unavailable"):
            return "The server could not confirm a local copy for a restore test. Make a new backup first."
        return restore_test(facts, site, backup["last_good"], "") if facts else ELSEWHERE
    if name == "unroute" and routed and has["unroute"] is None:
        if backup is not None:
            return ("The nightly backup is set up for this copy, and it needs the copy as it is now. Ask in the members' "
                    "channel before you take the public name off.")
        return Step("run", f"Take the public name off {site}. The copy itself stays. The same copy cannot get its name back.",
                    name, dict(base, record_sha256=has["kept"]["sha256"]))
    done = {"site-images": has["kept"], "export-upload": has["kept"], "rehearse": has["kept"], "keep": has["kept"],
            "route": has["route"], "https": has["https"], "unroute": has["unroute"], "backup-setup": backup}
    if done.get(name) is not None:
        return "This step was already used for this copy."
    if step is None:
        return ELSEWHERE
    if step.kind == "run":
        return f"The next step for {site} is `{step.name}`."
    return step.text


ELSEWHERE = "The site's choices are not on this computer. Go on from the computer that started it."


def send(gate, facts, step, **how):
    """Send one step through gate.run, which asks the person first. at names the server whose records gave this step."""
    if step.name == "keep":
        facts["keep_selection"] = step.fields["selection"]
        save_facts(gate, facts)
    if step.name == "export-upload":
        return gate.export_upload(facts["site"], facts["export"], {
            "dump_sha256": facts["dump"]["sha256"], "files_sha256": facts["files"]["sha256"]}, **how)
    return gate.run(step.name, prepared=(step.fields, {d: f"{d} for {step.fields['site']}, made by this command"
                                                       for d in step.documents}), **how)


def show_status(facts, records, step):
    site = site_of(records, facts["site"])
    backup = site["backup"] or {}
    good_at, _ = backup_result(backup, moment(records["at"]))
    done = lambda record, state: record is not None and record["state"] == state  # noqa: E731
    lines = ((site["export"], "the export is on the server"), (done(site["kept"], "kept"), "a checked copy is kept"),
             (done(site["route"], "routed"), "it has its public name"), (done(site["https"], "secured"), "HTTPS is on"),
             (records["store"] is not None, "the server knows your backup bucket"),
             (bool(backup.get("timer_on")), "the nightly backup is on"),
             (bool(good_at), "a backup was saved to your bucket"),
             (done(site["restore"], "complete"), "the latest restore test passed"))
    print(f"{facts['site']} for {facts['url']}:")
    for ok, text in lines:
        print(f"  [{'x' if ok else ' '}] {text}")
    print({"run": "Next: ", "wait": "Needs you: ", "stop": "Stopped: ", "done": ""}[step.kind] + step.text)
    if step.kind == "run":
        print(f"To go on, run this yourself in your own terminal:\n  {COMMAND} {facts['site']}")


def options_of(argv):
    parser = argparse.ArgumentParser(prog="siteworthy-gate care", description="Put one site in care, one approved step at a time.")
    parser.add_argument("site", help="a short name for the site: 3 to 40 lowercase letters, digits and hyphens")
    parser.add_argument("--export", help="your private directory (mode 700) with dump.sql and files.tar")
    parser.add_argument("--url", help="the address the site gets on this server, such as https://www.example.com")
    parser.add_argument("--source-url", help="the site's address inside the dump, if it cannot be read there")
    parser.add_argument("--table-prefix", help="the WordPress table prefix, if it cannot be read in the dump")
    parser.add_argument("--carry", help="wp-config.php constants to bring along, with commas between them")
    parser.add_argument("--www", action="store_true", help="also send www.<host> to --url")
    parser.add_argument("--backup-at", help=f"the nightly backup time, UTC (default: {BACKUP_AT})")
    parser.add_argument("--status", action="store_true", help="show what is done and what is next; reads only")
    return parser.parse_args(argv)


def main(gate, argv):
    options = options_of(argv)
    if not SITE.fullmatch(options.site):
        raise gate.Failed("the site name is 3 to 40 lowercase letters, digits and hyphens, and starts with a letter")
    values = gate.gate_values()
    facts = load_facts(gate, options.site, values)
    if options.status:
        if facts is None:
            raise gate.Failed(f"{options.site} was not started on this computer")
        records = read_records(gate, values, guided=True)
        show_status(facts, records, next_step(facts, records, values["host"]))
        return 0
    records = read_records(gate, values, guided=True)
    kept = site_of(records, options.site)["kept"]
    if facts is None:
        if kept is not None or site_of(records, options.site)["export"]:
            raise gate.Failed(f"the server already has a site named {options.site}, and it was not started on this "
                              "computer. Go on from the computer that started it, or use another name")
        facts = new_facts(gate, options, values)
    choose(gate, facts, options, kept)
    save_facts(gate, facts)
    print(f"{facts['site']}: from {facts['source_url']} to {facts['url']}, tables {facts['table_prefix']}*, export "
          f"{(facts['dump']['bytes'] + facts['files']['bytes']) / 1e6:.0f} MB.")
    previous = None
    while True:
        step = next_step(facts, records, values["host"])
        print("\n" + step.text, flush=True)
        if step.kind != "run":
            return 3 if step.kind == "stop" else 0
        if step.name == previous:
            print("The server does not show that step as done yet, so this command stops. Run it again to see what is next.")
            return 3
        code = send(gate, facts, step, at=values["host"])
        if code != 0:
            return code
        previous = step.name
        records = read_records(gate, values, guided=True)
