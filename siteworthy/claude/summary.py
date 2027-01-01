import contextlib
import datetime
import errno
import fcntl
import io
import json
import math
import os
import re
import selectors
import signal
import stat
import subprocess
import sys
import time
from types import SimpleNamespace

KEYS = (
    "host", "user", "state_dir", "receipt_log_dir", "maintenance_case",
    "advisory_dir", "coverage_report", "package_transactions",
    "maintenance_state_dir", "maintenance_plan", "recovery_run_dir",
    "recovery_plan_digest", "care_installation", "care_site",
    "care_backup_within", "care_recovery_within",
    "care_cycle_dir", "care_cycle_request_pin", "care_cycle_checker_key",
    "care_cycle_selection", "site_label", "voice", "invite",
)
# Local fields that are never passed to ssh or the remote server.
LOCAL_KEYS = ("voice", "invite")
VOICES = ("terse", "standard", "detailed")
VOICE_HINTS = {
    "terse": "Siteworthy voice preference: terse (strict short ASD-STE100 answers, facts and commands only, no extra commentary).",
    "standard": "Siteworthy voice preference: standard (concise ASD-STE100 at about 80%, natural and direct).",
    "detailed": "Siteworthy voice preference: detailed (full context, reasoning, and supporting evidence alongside facts).",
}
# The display name `siteworthy mcp --site-label` gives the care site; the
# reader checks the same form. `siteworthy status` has no such flag.
SITE_LABEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")
STATUS_HEADER = "Siteworthy operator status — Figaro".encode("utf-8")
SUMMARY_LINE = re.compile(
    r"Needs attention: [0-9]{1,12} · not known: [0-9]{1,12} · observed "
    r"(?:(?:[0-9]{1,12} s|[0-9]{1,12} min|[0-9]{1,12} h [0-9]{1,12} min|"
    r"[0-9]{1,12} d [0-9]{1,12} h) ago \([0-9]{1,12} s\)|"
    r"in the future \((?:[0-9]{1,12} s|less than 1 s) ahead\)|at an unknown time)"
)
COMPONENTS = r"[A-Za-z0-9][A-Za-z0-9._-]*(?:/[A-Za-z0-9][A-Za-z0-9._-]*)*"
# A named connection: ~/.config/siteworthy/connections/<name>. Only a name
# that matched this is ever printed.
NAME = re.compile(r"[a-z0-9][a-z0-9-]{0,62}")
# A reader whose sshd forces `siteworthy mcp` ignores the requested `status`
# and reads these requests from stdin instead; a server that runs `status`
# never reads them. One connection serves both kinds of server.
PROTOCOL = "2025-06-18"
MCP_REQUESTS = b"".join(json.dumps(message, separators=(",", ":")).encode() + b"\n" for message in (
    {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
        "protocolVersion": PROTOCOL, "capabilities": {},
        "clientInfo": {"name": "siteworthy-summary", "version": "1"}}},
    {"jsonrpc": "2.0", "method": "notifications/initialized"},
    {"jsonrpc": "2.0", "id": 2, "method": "tools/call",
     "params": {"name": "inventory_freshness", "arguments": {}}},
    {"jsonrpc": "2.0", "id": 3, "method": "tools/call",
     "params": {"name": "care_status", "arguments": {}}},
    {"jsonrpc": "2.0", "id": 4, "method": "tools/call",
     "params": {"name": "incident_list", "arguments": {}}},
))
AGE = r"(?:[0-9]{1,12} s|[0-9]{1,12} min|[0-9]{1,12} h [0-9]{1,12} min|[0-9]{1,12} d [0-9]{1,12} h)"
MCP_LINE = re.compile(
    r"snapshot (?:" + AGE + r"|stale|age not established \(reader clock\)) · care "
    r"(?:not declared|[0-9]{1,7} of [0-9]{1,7} fresh · (?:source integrity (?:verified|not verified)|server records (?:read, not signed|not read)))"
    r"(?: · (?:server restore (?:proven|proof too old|check failed|not proven|not known); )?"
    r"(?:[0-9]{1,7} of [0-9]{1,7} site restores proven|site restores not known)(?:, [0-9]{1,7} too old)?(?:, [0-9]{1,7} failed)?)?"
    r"(?: · (?:1 check|[0-9]{1,7} checks) not read)?"
    r"|partial snapshot " + AGE + r" · containerd comparison refused · care not declared"
)
# --check sends the setup skill's handshake and nothing else.
CHECK_REQUESTS = b"".join(json.dumps(message, separators=(",", ":")).encode() + b"\n" for message in (
    {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
        "protocolVersion": PROTOCOL, "capabilities": {},
        "clientInfo": {"name": "siteworthy-check", "version": "1"}}},
    {"jsonrpc": "2.0", "method": "notifications/initialized"},
    {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
))
CHECK_TOOLS = [
    "server_overview", "container_list", "image_list", "volume_list", "network_list",
    "dokploy_projects", "inventory_freshness", "host_packages", "care_status",
    "selected_operation", "care_events",
]
# The shapes of the gate's build label: `dev`, or `git describe --long` of a
# numeric tag or of the bare commit, with an optional `.dirty`. A version of
# any other shape is not printed.
VERSION = re.compile(
    r"dev|(?:v?[0-9]{1,9}(?:\.[0-9]{1,9}){0,3}(?:-[0-9A-Za-z]{1,32}(?:\.[0-9A-Za-z]{1,32}){0,3})?"
    r"-[0-9]{1,9}-g)?[0-9a-f]{12,40}(?:\.dirty)?"
)


# The plugin's own version is 0.<release>.0 from release 18 on (docs/releases.md).
# 0.1.0 predates that numbering and says nothing about a release.
PLUGIN_VERSION = re.compile(r"0\.([1-9][0-9]{0,8})\.0")
RELEASE_LINE = re.compile(r"Installed release: ([1-9][0-9]{0,8})")
# A server release says nothing about this client's source or what has shipped publicly.
KIT_UPDATE = ("For a private kit or unknown source, keep your kit and settings for rollback. Ask your operator for a signed update. "
              "If your current public source offers this release, run ")
CLAUDE_UPDATE = (KIT_UPDATE + "claude plugin marketplace update siteworthy-claude && "
                 "claude plugin update siteworthy@siteworthy-claude. If you installed the console from that source, "
                 "also run claude plugin update siteworthy-console@siteworthy-claude. Restart Claude Code")
CODEX_UPDATE = (KIT_UPDATE + "codex plugin marketplace upgrade siteworthy-agents, "
                "then restart ChatGPT or Codex")
ANTIGRAVITY_UPDATE = (KIT_UPDATE + "agy plugin install "
                      "https://github.com/masonjames/siteworthy-plugins/tree/main/siteworthy, then restart Antigravity")
GEMINI_UPDATE = KIT_UPDATE + "gemini extensions update siteworthy"
# Cursor has no update command for a plugin folder: the copy is the install.
CURSOR_UPDATE = (KIT_UPDATE[:-len("run ")] + "copy its siteworthy folder over ~/.cursor/plugins/local/siteworthy, "
                 "then restart Cursor")
# A Club member updates their own server (issue #1408). Only a Club server has
# this reader account, and install_server.py prints the same command.
CLUB_READER = "siteworthy-club-reader@"
SERVER_UPDATE = "curl -fsSL https://siteworthy.dev/server.sh | sudo sh -s -- --update"

# First-run start lines (issue #967). Each is fixed text; the Scanned and
# Member lines add only a site name of the SITE shape, a server name of the
# NAME shape and numbers.
NEW = "Siteworthy: new here. Ask Figaro how to start with or without an invite."
ENDED = ("Siteworthy: your Club membership ended. Your sites stay on your server. "
         "You can still approve changes, read receipts, restore a backup and keep your sites.")
AGENCY_ENDED = "Siteworthy: your Agency plan ended." + ENDED.split("ended.", 1)[1]
ENDINGS = {"club-ended": ENDED, "agency-ended": AGENCY_ENDED}
PLANS = {"club": "you are in the Club", "agency": "you are on an Agency plan"}
MEMBER = "Siteworthy: %s. Your server is not connected yet. Ask Figaro how to connect it."
# The Club's Member line says what is not done yet (issue #986): the account
# has no server, or this computer has no connection. Registering an existing
# server is optional (issue #1392), so the first line claims only the missing
# connection.
CLUB_NO_SERVER = "Siteworthy: you are in the Club. This computer is not connected to a server yet. Ask Figaro to connect your server or start a new one."
CLUB_SERVER = ("Siteworthy: you are in the Club. Your server %s is set up. "
               "This computer is not connected to it yet. Ask Figaro how to connect it.")
# A free scan kept on this computer stays shown after a sign-in.
KEPT_SCAN = "Siteworthy: kept from your free scan: "
WAITING = "access not confirmed. Check with the server owner before trying again."
REFUSED_NEXT = "Next step: fix that file as the reason says, or ask Figaro to help with setup."
UNREACHABLE_NEXT = ("Next step: make sure this computer can reach the server, "
                    "then ask Figaro to check the connection.")
# connect.sh names the reader with this SSH Host alias and makes this key.
INVITE_HOST = "siteworthy-agency-reader"
CLUB_ACCOUNTS = ("siteworthy-club-reader", "siteworthy-reader-only")  # reader_invite.py
INVITE_KEY = ".ssh/siteworthy_agency_reader_ed25519"
# ~/.config/siteworthy/first-run: what the scan client and the sign-in leave
# for the start line. It is data, read like a connection file.
FIRST_RUN = "first-run"
FIRST_RUN_KEYS = ("plan", "server", "scan_site", "scan_time", "scan_needs_you")
SCAN_KEYS = ("scan_site", "scan_time", "scan_needs_you")
SITE = re.compile(r"(?=[a-z0-9.-]{4,253}\Z)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+"
                  r"[a-z](?:[a-z0-9-]{0,61}[a-z0-9])?")
SCAN_TIME = re.compile(r"[1-9][0-9]{0,11}")
SCAN_COUNT = re.compile(r"0|[1-9][0-9]{0,5}")
# ~/.config/siteworthy/welcome: what the person told Figaro (issue #968).
# The person can save an answer with `siteworthy-mcp --remember <key>=<value>`; the
# start hooks only read it. Each value has one fixed start line.
WELCOME = "welcome"
REMEMBERED = {"reads": ("yes", "no"), "tour": ("shown",)}
READS = {"yes": "Siteworthy: you said Figaro may read by itself without asking each time.",
         "no": "Siteworthy: you said Figaro asks before each read."}
FIRST_CONNECTED = "Siteworthy: first connected session on this computer."
FIRST_WEEK_GOAL = "First-week goal: one site with a backup restored and checked."
# ~/.config/siteworthy/waiting: the connections whose last setup check did
# not confirm access (issue #969). One connection name per line, nothing
# else. connect.sh writes it; a reader that answers for a name removes that
# name. A name in it is only compared, never printed.
WAITING_FILE = "waiting"
# ~/.config/siteworthy/reader-key-expires: the day each connection's server last
# said it stops taking this computer's reader key (issue #1407), one
# <name>=<YYYYMMDD> per line. ssh refuses an ended key like any other, so only
# this record can say why.
KEY_DATES = "reader-key-expires"
KEY_DATE = re.compile(r"20[0-9]{6}")
KEY_WARN_DAYS = 7
KEY_RENEW = "Next step: ask Figaro for the command that renews it on your server."
MAX_LIST_PROFILES = 64


def plugin_version(root=None):
    """This plugin's version from its manifest, or None when it cannot be read."""
    root = root or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    try:
        with open(os.path.join(root, ".claude-plugin", "plugin.json"), "rb") as handle:
            data = handle.read(65537)
        version = json.loads(data.decode("utf-8")).get("version") if len(data) <= 65536 else None
    except (OSError, ValueError, AttributeError):
        return None
    return version if type(version) is str else None


def older_note(release, update, version=None):
    """One line saying this plugin is older than the server's installed release,
    with the client's update command; None when it is not older or either side
    is not known (a server that reports no release gives no note)."""
    version = plugin_version() if version is None else version
    match = PLUGIN_VERSION.fullmatch(version or "")
    if type(release) is not int or isinstance(release, bool) or not 0 < release < 10**9:
        return None
    if not match or match.group(1) == "1" or release <= int(match.group(1)):
        return None
    return ("Siteworthy plugin " + version + " is older than the server (release "
            + str(release) + "). Update it: " + update + ".")


def behind_note(release, argv, version=None):
    """One line saying a Club server is older than this plugin, with the
    server's update command; None for any other server and wherever
    older_note would not know. A plugin is published only with its release."""
    match = PLUGIN_VERSION.fullmatch((plugin_version() if version is None else version) or "")
    if type(release) is not int or release < 1 or not match or release >= int(match.group(1)):
        return None
    if not any(part.startswith(CLUB_READER) for part in argv):
        return None
    return ("Your server runs Siteworthy release " + str(release) + ". Release " + match.group(1)
            + " is out. To update the server, run this on it: " + SERVER_UPDATE)


def voice_hint(values):
    """One fixed SessionStart hint line for a validated `voice` preference,
    or None when `voice` is absent."""
    mode = values.get("voice") if isinstance(values, dict) else None
    return VOICE_HINTS.get(mode) if type(mode) is str else None


def meta_release(result):
    """The installed release an initialize result reports in _meta, or None."""
    meta = result.get("_meta") if type(result) is dict else None
    release = meta.get("siteworthy/installed_release") if type(meta) is dict else None
    return release if type(release) is int and 0 < release < 10**9 else None


def key_day(value):
    """The date of one YYYYMMDD text, or None."""
    try:
        return datetime.datetime.strptime(value, "%Y%m%d").date() if KEY_DATE.fullmatch(value) else None
    except (TypeError, ValueError):
        return None


def meta_key_day(result):
    """The reader key's end date an initialize result reports in _meta, or None."""
    meta = result.get("_meta") if type(result) is dict else None
    return key_day(meta.get("siteworthy/reader_key_expires")) if type(meta) is dict else None


def key_days_left(day):
    return (day - datetime.datetime.now(datetime.timezone.utc).date()).days


def key_day_words(day):
    return "%s %d, %d" % (day.strftime("%B"), day.day, day.year)


def key_dates(raw=None):
    """The kept dates. Only a named connection has one; an unnamed one reads no file."""
    return small_marker(KEY_DATES, lambda key, value: NAME.fullmatch(key) and key_day(value), raw=raw)


def keep_key_day(name, day):
    """Keep what the server that just answered for `name` said about its key:
    a date, or None for no date. Writes only a change; a failure changes no output,
    and a file that cannot be read is left as it is: it holds other connections' dates."""
    text = day.strftime("%Y%m%d") if day else None
    if not name:
        return
    try:
        directory = config_directory()
        try:
            lock_directory(directory)
            try:
                raw = private_file(KEY_DATES, directory, 4096, KEY_DATES)
            except FileNotFoundError:
                raw = b""
            dates = key_dates(raw)
            if dates.get(name) == text or (raw.strip(b"\n") and not dates):
                return
            dates.pop(name, None)
            if text:
                dates[name] = text
            data = "".join(key + "=" + dates[key] + "\n" for key in sorted(dates)).encode("ascii")
            if len(data) <= 4096:
                replace_private(directory, KEY_DATES, data)
        finally:
            os.close(directory)
    except (Refused, OSError, ValueError):
        pass


def key_warning(day):
    """The warning for a key that still works, from KEY_WARN_DAYS before its end, or None."""
    if day is None or key_days_left(day) > KEY_WARN_DAYS:
        return None
    left = key_days_left(day)
    return ("this computer's reader key stops working on " + key_day_words(day) + " (UTC)"
            + (", in %d day%s" % (left, "" if left == 1 else "s") if left > 0 else "")
            + ". Ask Figaro to renew it.")


def key_passed(name):
    """What to say when the server refused and the kept end date has passed, or
    None. The date is known; that it is the cause is not, so only the date is said."""
    day = key_day(key_dates().get(name)) if name else None
    if day is None or key_days_left(day) > 0:
        return None
    return "the end date of this computer's reader key has passed (" + key_day_words(day) + ")."


def fail(message):
    print("siteworthy-mcp: " + message, file=sys.stderr)
    sys.exit(2)


class Refused(Exception):
    """A refused connection file; the message is one fixed diagnostic."""


UNSAFE = "unsafe connection file"
CONFIG = "~/.config/siteworthy"
DIRECTORY = " must be a directory you own with mode 700"
REGULAR = " must be a regular file you own with mode 600"


def unsafe(part, clause):
    # Only fixed paths relative to ~ (and a validated connection name) are
    # named; never HOME's value or file contents.
    return Refused(UNSAFE + ": " + CONFIG + ("/" + part if part else "") + clause)


def labelled(error, part, clause):
    # A missing part keeps its own exception, labelled for a launcher that
    # reports it as refused; any other failure is refused for that part.
    if isinstance(error, FileNotFoundError):
        error.unsafe = str(unsafe(part, clause))
        return error
    return unsafe(part, clause)


def invalid(key):
    # Only closed, known key names can appear in a diagnostic.
    raise Refused("invalid connection key: " + (key if key in KEYS else "unknown"))


def private_directory(name, parent=None, part=None):
    # A directory owned by this user, mode 0700, never through a symlink.
    try:
        fd = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent)
    except (OSError, ValueError) as error:
        raise labelled(error, part, DIRECTORY) from None
    try:
        info = os.fstat(fd)
    except OSError:
        os.close(fd)
        raise unsafe(part, DIRECTORY) from None
    if info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o700:
        os.close(fd)
        raise unsafe(part, DIRECTORY)
    return fd


def config_directory():
    home = os.environ.get("HOME", "")
    if not os.path.isabs(home):
        raise Refused(UNSAFE + ": HOME is not an absolute path")
    return private_directory(os.path.join(home, ".config/siteworthy"))


def private_file(name, directory, limit, part):
    # A regular file owned by this user, mode 0600, never through a symlink.
    try:
        fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
    except (OSError, ValueError) as error:
        raise labelled(error, part, REGULAR) from None
    try:
        with os.fdopen(fd, "rb") as stream:
            info = os.fstat(stream.fileno())
            if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                    or stat.S_IMODE(info.st_mode) != 0o600):
                raise unsafe(part, REGULAR)
            raw = stream.read(limit + 1)
    except OSError:
        raise unsafe(part, REGULAR) from None
    if len(raw) > limit:
        raise unsafe(part, " is over %d KiB" % (limit // 1024))
    return raw


def has_gate():
    """Whether this computer keeps a gate (gate.py): most never send a change."""
    try:
        directory = config_directory()
    except FileNotFoundError:
        return False
    try:
        return any(name == "gate" or name.startswith("gate@") for name in os.listdir(directory))
    finally:
        os.close(directory)


ANY_CONNECTION = object()


def connection(name=None, *, expected=ANY_CONNECTION):
    """Read the single `connection` file, or with a `connections` directory the
    named file (or the one `current` names). The returned values carry the
    connection's name under "name" in the named form. A refusal or missing
    file after the name is known carries it as `connection_name`. A running
    proxy can require its original selection before opening a named file."""
    directory = config_directory()
    try:
        try:
            named = private_directory("connections", directory, "connections")
        except FileNotFoundError:
            named = None
        if named is None:
            if expected is not ANY_CONNECTION and expected is not None:
                raise Refused("connection changed")
            if name is not None:
                raise labelled(FileNotFoundError(errno.ENOENT, "no connections directory"),
                               "connections", DIRECTORY)
            raw = private_file("connection", directory, 65536, "connection")
        else:
            try:
                try:
                    os.stat("connection", dir_fd=directory, follow_symlinks=False)
                except FileNotFoundError:
                    pass
                else:
                    raise Refused("connection and connections both present")
                if name is None:
                    try:
                        current = private_file("current", directory, 4096, "current")
                    except FileNotFoundError:
                        raise Refused("no current connection") from None
                    current = current.decode("ascii", errors="replace")
                    if current.endswith("\n"):
                        current = current[:-1]
                    if not NAME.fullmatch(current):
                        raise Refused("invalid connection name")
                    name = current
                if expected is not ANY_CONNECTION and expected != name:
                    raise Refused("connection changed")
                try:
                    raw = private_file(name, named, 65536, "connections/" + name)
                    values = parse(raw, name)
                except (Refused, OSError) as failure:
                    failure.connection_name = name
                    raise
            finally:
                os.close(named)
    finally:
        os.close(directory)
    if named is None:
        return parse(raw)
    values["name"] = name
    return values


def lock_directory(directory):
    """Take the writer lock on the open config directory, or raise BlockingIOError
    after a second. Closing the directory releases it."""
    deadline = time.monotonic() + 1
    while True:
        try:
            fcntl.flock(directory, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return
        except BlockingIOError:
            if time.monotonic() >= deadline:
                raise
            time.sleep(0.02)


def replace_private(directory, name, data):
    """Replace `name` in `directory` atomically with a mode 600 file that holds
    `data`. A symlink at `name` is replaced, never followed."""
    temporary = name + ".tmp"
    try:
        os.unlink(temporary, dir_fd=directory)
    except FileNotFoundError:
        pass
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                 0o600, dir_fd=directory)
    try:
        with os.fdopen(fd, "wb") as stream:
            os.fchmod(stream.fileno(), 0o600)
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, name, src_dir_fd=directory, dst_dir_fd=directory)
    except OSError:
        try:
            os.unlink(temporary, dir_fd=directory)
        except FileNotFoundError:
            pass
        raise
    os.fsync(directory)


def use(name):
    """Make `current` name a connection that reads cleanly, atomically. It
    starts nothing; the MCP server and summary read `current` when they start."""
    connection(name)
    directory = config_directory()
    try:
        replace_private(directory, "current", (name + "\n").encode("ascii"))
    finally:
        os.close(directory)


_reader_invite = None


def invite_module():
    """Use the matching kit helper only for named invitations, under python -I."""
    global _reader_invite
    if _reader_invite is None:
        import importlib.util
        spec = importlib.util.spec_from_file_location("siteworthy_reader_invite",
                                                     os.path.join(os.path.dirname(__file__), "reader_invite.py"))
        module = importlib.util.module_from_spec(spec)
        sys.dont_write_bytecode = True
        spec.loader.exec_module(module)
        _reader_invite = module
    return _reader_invite


def parse(raw, name=None):
    values = {}
    for line in raw.decode("utf-8", errors="replace").split("\n"):
        if not line:
            continue
        key, separator, value = line.partition("=")
        if not separator or key not in KEYS or key in values:
            invalid(key)
        if key == "host":
            valid = re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9.-]*", value)
        elif key == "user":
            valid = re.fullmatch(r"[a-z0-9][a-z0-9_-]*", value)
        elif key in ("care_backup_within", "care_recovery_within"):
            valid = re.fullmatch(r"[0-9]+[hms]", value)
        elif key in ("care_installation", "care_site"):
            valid = re.fullmatch(COMPONENTS, value)
        elif key == "site_label":
            valid = SITE_LABEL.fullmatch(value)
        elif key == "voice":
            valid = value in VOICES
        elif key == "invite":
            valid = re.fullmatch(r"[a-z0-9][a-z0-9-]{0,62}:[0-9a-f]{64}", value)
        else:
            valid = re.fullmatch("/" + COMPONENTS, value)
        if not valid:
            invalid(key)
        values[key] = value
    for key in ("host", "state_dir"):
        if key not in values:
            invalid(key)
    for left, right in (("maintenance_state_dir", "maintenance_plan"),
                        ("recovery_run_dir", "recovery_plan_digest")):
        if (left in values) != (right in values):
            invalid(right if left in values else left)
    cycle_keys = ("care_cycle_dir", "care_cycle_request_pin", "care_cycle_checker_key")
    cycle = any(key in values for key in cycle_keys)
    descriptor = "care_cycle_selection" in values
    if descriptor and cycle:
        invalid("care_cycle_selection")
    if (cycle or descriptor) and "receipt_log_dir" in values:
        invalid("receipt_log_dir")
    if cycle:
        for key in cycle_keys:
            if key not in values:
                invalid(key)
    care = {"care_installation", "care_site", "care_backup_within", "care_recovery_within"}
    if care.intersection(values) or cycle or descriptor:
        for key in ("care_installation", "care_site"):
            if key not in values:
                invalid(key)
        if not cycle and not descriptor and "receipt_log_dir" not in values:
            invalid("receipt_log_dir")
        if not {"care_backup_within", "care_recovery_within"}.intersection(values):
            invalid("care_backup_within")
    # A label names the care site; without one there is nothing to name.
    if "site_label" in values and "care_site" not in values:
        invalid("site_label")
    if "invite" in values or values["host"].lower().rstrip(".").endswith(".siteworthy-invite.invalid"):
        if "invite" not in values:
            invalid("invite")
        try:
            reader_invite = invite_module()
        except (ImportError, OSError):
            invalid("invite")
        try:
            reader_invite.verify(values, name)
        except (OSError, ValueError, reader_invite.Refused, subprocess.SubprocessError):
            invalid("invite")
    values.setdefault("user", "siteworthy")
    return values


def marker_bytes(name):
    directory = config_directory()
    try:
        return private_file(name, directory, 4096, name)
    finally:
        os.close(directory)


def small_marker(name, valid, *, raw=None):
    """Read a small marker or parse bytes already read under the writer lock.
    A refused file is ignored as a whole, so its text can never reach a start line."""
    if raw is None:
        try:
            raw = marker_bytes(name)
        except (Refused, OSError, ValueError):
            return {}
    values = {}
    try:
        lines = raw.decode("ascii").split("\n")
    except UnicodeError:
        return {}
    for line in lines:
        if not line:
            continue
        key, separator, value = line.partition("=")
        if not separator or key in values or not valid(key, value):
            return {}
        values[key] = value
    return values


def first_run_marker(*, raw=None):
    """The validated `first-run` values, or {} when the file is absent or is
    not exactly the documented shape."""
    patterns = {"server": NAME, "scan_site": SITE, "scan_time": SCAN_TIME, "scan_needs_you": SCAN_COUNT}
    values = small_marker(FIRST_RUN, lambda key, value: key in FIRST_RUN_KEYS and bool(
        (value in PLANS or value in ENDINGS) if key == "plan" else patterns[key].fullmatch(value)), raw=raw)
    if any(key in values for key in SCAN_KEYS) and not all(key in values for key in SCAN_KEYS):
        return {}
    if "server" in values and values.get("plan") != "club":
        return {}
    return values


def locked_first_run(directory):
    """For writers holding the directory lock. Never overwrite a refused marker."""
    try:
        raw = private_file(FIRST_RUN, directory, 4096, FIRST_RUN)
    except FileNotFoundError:
        return {}
    values = first_run_marker(raw=raw)
    if raw.strip(b"\n") and not values:
        raise Refused("cannot change an invalid first-run file")
    return values


def welcome_memory(directory=None):
    """Return the saved preferences, {} if absent, or None if unsafe or invalid."""
    try:
        raw = marker_bytes(WELCOME) if directory is None else private_file(WELCOME, directory, 4096, WELCOME)
    except FileNotFoundError:
        return {}
    except (Refused, OSError, ValueError):
        return None
    return small_marker(WELCOME, lambda key, value: key in REMEMBERED and value in REMEMBERED[key],
                        raw=raw) or None


def memory_lines(memory, connected):
    """The fixed start lines that tell Figaro what it remembers. Nothing is
    said for a question not asked yet; Figaro asks it once."""
    lines = []
    if memory.get("reads") in READS:
        lines.append(READS[memory["reads"]])
    if connected and memory.get("tour") != "shown":
        lines.append(FIRST_CONNECTED)
    return lines


def remember(setting):
    """Keep one answer in ~/.config/siteworthy/welcome, atomically, with the
    connection file's rules. Only the closed settings in REMEMBERED are kept.
    The directory is made with mode 700 when it does not exist yet."""
    key, _, value = setting.partition("=")
    if value not in REMEMBERED.get(key, ()):
        fail("unsupported launcher arguments")
    home = os.environ.get("HOME", "")
    if not os.path.isabs(home):
        fail(UNSAFE + ": HOME is not an absolute path")
    path = os.path.join(home, ".config/siteworthy")
    try:
        if not os.path.lexists(path):
            os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
            try:
                os.mkdir(path, 0o700)
            except FileExistsError:
                pass  # Another writer won creation. Validate its directory below.
        directory = config_directory()
    except Refused as refusal:
        fail(str(refusal))
    except (OSError, ValueError):
        fail(UNSAFE)
    try:
        # A concurrent tour must not overwrite a new read choice.
        lock_directory(directory)
        memory = welcome_memory(directory)
        if memory is None:
            if key != "reads":
                fail("cannot save the tour until you choose reads=yes or reads=no")
            memory = {}
        memory[key] = value
        text = "".join(k + "=" + memory[k] + "\n" for k in sorted(memory))
        replace_private(directory, WELCOME, text.encode("ascii"))
    except OSError:
        fail("cannot keep the answer in ~/.config/siteworthy/welcome")
    finally:
        os.close(directory)


_daily_week = None


def week_module():
    """Keep the reader and offline start independent of network and account client code."""
    global _daily_week
    if _daily_week is None:
        import importlib.util
        spec = importlib.util.spec_from_file_location("siteworthy_daily_week",
                                                     os.path.join(os.path.dirname(__file__), "daily_week.py"))
        module = importlib.util.module_from_spec(spec)
        sys.dont_write_bytecode = True
        spec.loader.exec_module(module)
        _daily_week = module
    return _daily_week


week_files = SimpleNamespace(config_directory=config_directory, private_file=private_file, SITE=SITE, Refused=Refused)


def claim_line(filename, signal, directory_for=config_directory):
    """Only one local session can claim a particular optional post-report line."""
    try:
        directory = directory_for()
    except (OSError, Refused, ValueError):
        return
    try:
        fd = os.open(filename, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                     0o600, dir_fd=directory)
        os.close(fd)
        os.fsync(directory)
    except OSError:
        return
    finally:
        os.close(directory)
    print(signal)


def waiting_names():
    """The connection names in `waiting`, or an empty set when the file is
    absent or breaks any rule: one name of the NAME shape on each line, every
    line ending in a newline, no repeats, ASCII, at most 4 KiB, and the
    connection file's rules. A refused file is ignored as a whole."""
    try:
        directory = config_directory()
    except (Refused, OSError, ValueError):
        return frozenset()
    try:
        raw = private_file(WAITING_FILE, directory, 4096, WAITING_FILE)
    except (Refused, OSError, ValueError):
        return frozenset()
    finally:
        os.close(directory)
    try:
        lines = raw.decode("ascii").split("\n")
    except UnicodeError:
        return frozenset()
    if lines.pop() != "" or len(set(lines)) != len(lines):
        return frozenset()
    if not all(NAME.fullmatch(line) for line in lines):
        return frozenset()
    return frozenset(lines)


def accepted(name):
    """A reader answered for `name`, so its key is accepted: drop the name
    from `waiting`, and remove the file when no name is left. It writes only
    after an answer and only when the file lists that name. A failure is
    ignored and changes no output. connect.sh records named connections
    only, and the record is opened only when it exists, so a connected
    session with no record reads no file beyond its connection."""
    if name is None:
        return
    try:
        directory = config_directory()
    except (Refused, OSError, ValueError):
        return
    lock = None
    try:
        try:
            os.stat(WAITING_FILE, dir_fd=directory, follow_symlinks=False)
        except FileNotFoundError:
            return
        # Serialize the whole read and removal with connect.sh, including
        # the last-name unlink. On contention a later answer can clear it.
        lock = os.open(os.environ["HOME"], os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        names = waiting_names()
        if name not in names:
            return
        rest = sorted(names - {name})
        if rest:
            replace_private(directory, WAITING_FILE, "".join(n + "\n" for n in rest).encode("ascii"))
        else:
            os.unlink(WAITING_FILE, dir_fd=directory)
    except OSError:
        pass
    finally:
        if lock is not None:
            os.close(lock)
        os.close(directory)


def connections_directory():
    directory = config_directory()
    try:
        return private_directory("connections", directory, "connections")
    finally:
        os.close(directory)


def connection_metadata(name, active=False):
    """Map a validated connection profile name to safe display metadata."""
    label = " ".join(part.capitalize() for part in name.split("-") if part)
    scope = "lab" if name == "lab" else "unclassified"
    return {"name": name, "label": label, "scope": scope, "active": bool(active)}


def list_connections(current=None):
    """Read-only list of validated connection profile metadata in
    ~/.config/siteworthy/connections/. Strictly checks 0700 directories, 0600
    regular files owned by this user (no symlinks), and NAME regex. Never reads
    or exposes hostnames, IPs, SSH keys, or secrets."""
    try:
        directory = config_directory()
    except (Refused, OSError, ValueError):
        return []
    try:
        try:
            named = private_directory("connections", directory, "connections")
        except (Refused, OSError, ValueError):
            return []
        try:
            try:
                os.stat("connection", dir_fd=directory, follow_symlinks=False)
            except FileNotFoundError:
                pass
            else:
                return []
            if current is None:
                try:
                    raw_current = private_file("current", directory, 4096, "current")
                except (Refused, OSError, ValueError):
                    active_name = None
                else:
                    text_current = raw_current.decode("ascii", errors="replace")
                    if text_current.endswith("\n"):
                        text_current = text_current[:-1]
                    active_name = text_current if NAME.fullmatch(text_current) else None
            else:
                active_name = current if isinstance(current, str) and NAME.fullmatch(current) else None
            names = []
            with os.scandir(named) as entries:
                for entry in entries:
                    if not NAME.fullmatch(entry.name):
                        continue
                    if len(names) >= MAX_LIST_PROFILES:
                        break
                    try:
                        fd = os.open(entry.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=named)
                    except (OSError, ValueError):
                        continue
                    try:
                        info = os.fstat(fd)
                    except OSError:
                        continue
                    finally:
                        os.close(fd)
                    if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                            or stat.S_IMODE(info.st_mode) != 0o600):
                        continue
                    names.append(entry.name)
        finally:
            os.close(named)
    finally:
        os.close(directory)
    return [connection_metadata(name, active=(name == active_name)) for name in sorted(names)]


def local_connections():
    """Explicit local check only. Never start SSH or change the selection."""
    selected = connection()
    current = selected.get("name")
    if current is None:
        return ["single connection"], "single connection", False

    named = connections_directory()
    try:
        # Named invitations can require a local key check per profile.
        candidates = []
        with os.scandir(named) as entries:
            for entry in entries:
                if NAME.fullmatch(entry.name):
                    if len(candidates) >= MAX_LIST_PROFILES:
                        fail("too many local connections to list. Use --current to check the selection")
                    candidates.append(entry.name)
        if current not in candidates:
            raise Refused("connection changed")
        names = [current]
        for name in candidates:
            if name != current:
                try:
                    raw = private_file(name, named, 65536, "connections/" + name)
                    parse(raw, name)
                except (Refused, OSError, ValueError):
                    continue
                names.append(name)
    finally:
        os.close(named)
    # Avoid printing a stale selection after an interrupted or slow check.
    if connection(expected=current) != selected:
        raise Refused("connection changed")
    return sorted(names), current, len(names) != len(candidates)


def first_run_lines(marker, now=None):
    """The start lines with no connection: Member, Scanned or New. A Member
    line says the plan and what is not done yet; an earlier free scan follows
    it, so a sign-in never hides the scan."""
    scan = scan_fact(marker, now)
    if "plan" not in marker:
        return [NEW] if scan is None else ["Siteworthy: " + scan + " Ask Figaro about this scan."]
    if marker["plan"] in ENDINGS:
        line = ENDINGS[marker["plan"]]
    elif marker["plan"] != "club":
        line = MEMBER % PLANS[marker["plan"]]
    else:
        line = CLUB_SERVER % marker["server"] if "server" in marker else CLUB_NO_SERVER
    return [line] + ([] if scan is None else [KEPT_SCAN + scan])


def newest_scan(marker):
    """Use saved counts for a strictly newer scan. On ties or unreadable
    memory, keep the marker alone. Never combine facts from two scans."""
    # The launcher runs `python3 -I`, which leaves this directory out of
    # sys.path. Load the sibling module from here and write no bytecode
    # into the plugin tree.
    here = os.path.dirname(os.path.abspath(__file__))
    if here not in sys.path:
        sys.path.insert(0, here)
    sys.dont_write_bytecode = True
    try:
        # Run as a script, this file is `__main__`; scan_memory imports
        # `summary` again, so its Refused is that module's class.
        from scan_memory import Refused as MemoryRefused, latest_for_start
    except ImportError:
        return marker
    try:
        latest = latest_for_start()
    except (MemoryRefused, Refused, OSError, ValueError, TypeError, KeyError):
        return marker
    if not latest:
        return marker
    site, stamp, counts, all_groups = latest
    if "scan_time" in marker and int(marker["scan_time"]) >= stamp:
        return marker
    return {"scan_site": site, "scan_time": stamp, "counts": counts, "all_groups": all_groups}


def saved_findings(marker, dated):
    """Summarize only the checks on file, without a verdict about the site now."""
    if "counts" not in marker:
        # The legacy marker counts problems but says nothing about unanswered checks.
        n = int(marker["scan_needs_you"])
        return ("The saved count does not say if every check finished." if n == 0 else
                "1 thing needed you." if n == 1 else "%d things needed you." % n)
    counts = marker["counts"]
    parts = []
    for mark, one, many in (("●", "check failed", "checks failed"),
                            ("◐", "check needed you", "checks needed you"),
                            ("◌", "check was unknown", "checks were unknown")):
        n = counts[mark]
        if n:
            parts.append("%d %s." % (n, one if n == 1 else many))
    if not marker["all_groups"]:
        parts.append("Some groups had no saved results.")
    if parts:
        return " ".join(parts)
    if not dated:
        return "The saved date is in the future."
    return "All %d saved checks passed." % counts["○"]


def scan_fact(marker, now=None):
    """`<site> was checked <age>. <found>.`, or None with no scan kept. The
    newer of the marker's scan and the scan client's memory (issue #980) is
    said."""
    marker = newest_scan(marker)
    if "scan_site" not in marker:
        return None
    age = int(time.time() if now is None else now) - int(marker["scan_time"])
    days = age // 86400
    if age < 0:
        when = "at an unknown time"
    elif days < 1:
        when = "less than 1 day ago"
    else:
        when = "%d day%s ago" % (days, "" if days == 1 else "s")
    return marker["scan_site"] + " was checked " + when + ". " + saved_findings(marker, age >= 0)


def rejoin_hint():
    """Give Figaro the optional rejoin line once per computer, even across sessions."""
    if first_run_marker().get("plan") != "club-ended":
        return
    try:
        directory = config_directory()
        try:
            fd = os.open("rejoin-shown", os.O_CREAT | os.O_EXCL | os.O_WRONLY,
                         0o600, dir_fd=directory)
            os.close(fd)
        finally:
            os.close(directory)
    except (Refused, OSError):
        # No durable claim, no pitch. A failed write never blocks help.
        return
    print("To rejoin, open your account at https://account.siteworthy.dev and choose the Club.")


def from_invite(values):
    """True for a connection connect.sh wrote, with the reader key it made."""
    if "invite" in values:
        return True  # parse already checked this server's alias and both keys
    if values.get("host") != INVITE_HOST:
        return False
    try:
        return stat.S_ISREG(os.lstat(os.path.join(os.environ.get("HOME", ""), INVITE_KEY)).st_mode)
    except (OSError, ValueError):
        return False


def start(update=CLAUDE_UPDATE, memory=False):
    """Print the session's start lines for one of the five first-run states.
    Only a connection that reads cleanly starts ssh; every other state is
    decided from local files and prints fixed lines. With `memory`, the start
    hooks of Claude Code and Antigravity add
    what Figaro remembers (issue #968). A saved no or an unusable preference
    file skips their status read. The Hermes note uses `--summary` independently."""
    marker = first_run_marker() if memory else None
    remembered = welcome_memory() if memory else {}
    ended = ENDINGS.get((marker or {}).get("plan"))
    if ended:
        print(ended)
    skip_status = remembered is None or remembered.get("reads") == "no"
    connected, _ = state_lines(update, marker, session_start=memory, skip_status=skip_status)
    if memory:
        for line in memory_lines(remembered or {}, connected):
            print(line)


def start_hook():
    """Print the start lines as Claude Code's SessionStart JSON. Plain hook output
    reaches only the model, so `systemMessage` shows the person the same lines,
    without the fixed lines that speak to Figaro (issue #1411)."""
    for_figaro = {*READS.values(), FIRST_CONNECTED, *VOICE_HINTS.values()}
    buffer = io.StringIO()
    with contextlib.redirect_stdout(buffer):
        start(memory=True)
    lines = buffer.getvalue().splitlines()
    print(json.dumps({
        "systemMessage": "\n".join(line for line in lines if line not in for_figaro),
        "hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": "\n".join(lines)}}))


def state_lines(update, marker=None, *, session_start=False, skip_status=False):
    """Print one state's lines. Returns whether a reader answered (Connected)
    and the named connection's name, or None."""
    try:
        values = connection()
    except FileNotFoundError as missing:
        if getattr(missing, "connection_name", None):
            # `current` names a file that is not there: a refusal, not a first run.
            print("Siteworthy: not connected: connection file refused ("
                  + getattr(missing, "unsafe", UNSAFE) + ")")
            print(REFUSED_NEXT)
            return False, None
        given = marker
        marker = first_run_marker() if given is None else given
        week_line = week_module().start_line(week_files, marker) if os.environ.get("SITEWORTHY_SCAN_URL") != "" else None
        if week_line:
            print(week_line)
            return False, None
        for line in first_run_lines(marker):
            if given is None or line not in ENDINGS.values():
                print(line)
        return False, None
    except Refused as refusal:
        print("Siteworthy: not connected: connection file refused (" + str(refusal) + ")")
        print(REFUSED_NEXT)
        return False, None
    except (OSError, ValueError, UnicodeError):
        print("Siteworthy: not connected: connection file refused (" + UNSAFE + ")")
        print(REFUSED_NEXT)
        return False, None
    name = values.get("name")
    if skip_status:
        # The local selection alone cannot confirm access or finish the tour.
        prefix = "Siteworthy" + (" (" + name + ")" if name else "")
        print(prefix + ": status not checked. Ask Figaro to check it.")
        ending = name and (key_passed(name) or key_warning(key_day(key_dates().get(name))))
        if ending:
            print(prefix + ": " + ending)
        connected = False
    else:
        connected = status_summary(ssh_argv(values, is_summary=True), name, update,
                                   waiting=lambda: is_waiting(values), session_start=session_start)
        if connected:
            accepted(name)
    hint = voice_hint(values)
    if hint:
        print(hint)
    return connected, name


def is_waiting(values):
    """True when connect.sh could not confirm access to this connection:
    its name is in `waiting`, and it is connect.sh's connection with its key."""
    return values.get("name") in waiting_names() and from_invite(values)


def refused_while_waiting(values=None):
    """For the console proxy (issue #969): True when the current connection is
    recorded as waiting and one handshake is refused at once (ssh exit 255
    before the deadline). A handshake that answers clears the record. ssh
    starts only while the record lists the current connection."""
    if values is None:
        try:
            values = connection()
        except (OSError, Refused, ValueError, UnicodeError):
            return False
    if not is_waiting(values):
        return False
    code, output, failure = exchange(ssh_argv(values), CHECK_REQUESTS)
    if failure is None and code == 255:
        return True
    if failure is None and code == 0 and type(handshake(output)) is tuple:
        accepted(values["name"])
    return False


class Interrupted(KeyboardInterrupt):
    """SIGTERM or SIGHUP, handled exactly like SIGINT: the ssh group is killed
    and the launcher exits 2 without a traceback."""


def interrupted(signum, frame):
    raise Interrupted()


def kill_group(process):
    # Kill whatever the ssh session started and still runs. A leader that was
    # already reaped is signalled only through its group, never by a pid that
    # may since belong to someone else.
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except OSError:
        if process.returncode is None:
            process.kill()


def unique(pairs):
    # A repeated member could hide one value behind another; refuse it.
    keys = [key for key, _ in pairs]
    if len(set(keys)) != len(keys):
        raise ValueError("duplicate member")
    return dict(pairs)


def finite(text):
    value = float(text)
    if not math.isfinite(value):
        raise ValueError("non-finite number")
    return value


def refuse(text):
    raise ValueError("non-standard constant")


def count(value, limit):
    # bool is an int subclass in Python; neither it nor a float is a count.
    if type(value) is not int or not 0 <= value <= limit:
        raise ValueError("count")
    return value


def text(value):
    if type(value) is not str:
        raise ValueError("string")
    return value


def section(value):
    if type(value) is not dict:
        raise ValueError("object")
    return value


def human_age(seconds):
    seconds = int(seconds)
    if seconds < 60:
        return "%d s" % seconds
    if seconds < 3600:
        return "%d min" % (seconds // 60)
    if seconds < 86400:
        return "%d h %d min" % (seconds // 3600, seconds % 3600 // 60)
    return "%d d %d h" % (seconds // 86400, seconds % 86400 // 3600)


# Failed checks of one part of the snapshot, which neither its age nor care rests
# on (the mod's failedPart). A source not named here can touch anything.
CHECKS = frozenset((
    "docker", "dokploy", "host-updater", "tailscale-service", "tailscale-prefs",
    "host-service-image", "host-service-libc", "host-boot-artifacts",
    "snap-service", "snap-inventory", "snap-system", "apt-policy", "apt-authentication",
    "docker-components/containerd", "docker-components/runc", "docker-components/docker-init",
))


def collected(data):
    # Any other collection failure leaves the snapshot incomplete: nothing else is read.
    omitted = count(data.get("failures_omitted", 0), 10 ** 6)
    if type(data.get("failures")) is not list or omitted:
        raise ValueError("collection failure")
    for failure in data["failures"]:
        source = text(section(failure)["source"])
        if source not in CHECKS and not source.startswith("host-packages/"):
            raise ValueError("collection failure")
    return text(data["reader_clock_status"]) == "ok"


def open_failures(data):
    """The failed checks someone can clear. The reader records when the collector's
    own sandbox refused the containerd comparison (the mod's sandboxedCheck)."""
    if data.get("service_image_sandboxed") is not True:
        return data["failures"]
    return [f for f in data["failures"] if f != {"source": "host-service-image", "class": "refused"}]


def selected_scope(freshness, care):
    # Only two absent labels mean host scope. A label never grants access.
    if "evidence_scope" not in freshness and "evidence_scope" not in care:
        return None
    scope = section(freshness["evidence_scope"])
    if (scope != section(care["evidence_scope"]) or scope.get("kind") != "selected-site"
            or not text(scope["untrusted_installation_ref"]) or not text(scope["untrusted_site_ref"])):
        raise ValueError("selected site")
    return scope


def same_snapshot(freshness, care, inventory_only):
    # The reader may reload the snapshot between calls.
    scoped = selected_scope(freshness, care) is not None
    if "observed_at" not in freshness and "observed_at" not in care:
        # Older inventory-only replies have no care result to age. Never
        # grant this exception to a partial snapshot or a declared check.
        return inventory_only and not scoped and not freshness["failures"] and not care["failures"]
    observed = text(freshness["observed_at"])
    # Host times are normalized to Z. Selected-site times keep the original UTC offset.
    if observed != care["observed_at"] or (not scoped and not observed.endswith("Z")):
        return False
    reader_timestamp(observed)
    return True


def reader_timestamp(observed):
    match = re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}"
                         r"(?:[.]([0-9]{1,9}))?(?:Z|[+-]00:00)", text(observed))
    if not match:
        raise ValueError("reader timestamp")
    second = datetime.datetime.strptime(observed[:19], "%Y-%m-%dT%H:%M:%S")
    return second, int((match[1] or "").ljust(9, "0"))


def snapshot_age(freshness):
    # Go's Duration.Seconds can be fractional. A fresh snapshot is at most a day old.
    age, stale = freshness["age_seconds"], freshness["stale"]
    if (type(stale) is not bool or type(age) not in (int, float)
            or not 0 <= age <= (10 ** 12 if stale else 86400)):
        raise ValueError("snapshot age")
    return age


def partial_inventory(freshness, care):
    # The reader repeats a host collection failure on both tools. Match just
    # the independent containerd comparison and an explicit empty declaration.
    # Restrict both projections to their host fields. A selection, receipt,
    # scoped answer or other evidence needs the full reader.
    common = {"notice", "observed_at", "reader_clock_status", "failures", "failures_omitted", "stale_sources", "oldest_source"}
    if (set(freshness) - common - {"age_seconds", "stale", "sources"}
            or set(care) - common - {"care_status", "care_expectations", "receipt_log"}
            or freshness["stale"] or not 0 <= freshness["age_seconds"] <= 86400):
        return False
    for data in (freshness, care):
        if (data.get("failures") != [{"source": "host-service-image", "class": "refused"}]
                or count(data.get("failures_omitted", 0), 10 ** 6)
                or data["reader_clock_status"] != "ok"):
            return False
    return (len(care["care_status"]) == 3 and care["care_expectations"] is None
            and care["receipt_log"] is None)


def server_label(replies):
    """A host reader's display name, independent of the local connection."""
    if any({"evidence_scope", "selected_container_count"}.intersection(replies[i]["structuredContent"]) for i in (2, 3)):
        return None
    meta = replies[1].get("_meta")
    member = meta.get("siteworthy/server_label") if type(meta) is dict else None
    if (type(member) is not dict or set(member) != {"notice", "untrusted_label"}
            or type(member["notice"]) is not str):
        return None
    label = member["untrusted_label"]
    if type(label) is str and len(label) <= 64 and all(SITE_LABEL.fullmatch(word) for word in label.split(" ")):
        return label
    return None


INCIDENTS_UNKNOWN = "incidents not known"


def incident_words(message):
    """What the first line says before the care word: "" when nothing is open
    or the reader has no incident_list (an older or a selected-site reader).
    An answer which cannot be read is said, never passed over as none open."""
    unknown = INCIDENTS_UNKNOWN
    try:
        if message is None:
            return unknown
        if "error" in message:
            return "" if section(message["error"]).get("code") in (-32601, -32602) else unknown
        result = section(message["result"])
        if result.get("isError", False) is not False:
            return unknown
        found = section(section(result["structuredContent"])["incident_list"])
        rows = [section(row) for row in found["incidents"]]
        urgent = [row for row in rows if text(row["severity"]) in ("critical", "urgent")]
        if count(found["open"], 1000) != len(rows) or count(found["urgent"], 1000) != len(urgent):
            return unknown
        if urgent:
            states = {text(row["evidence"]) for row in urgent}
            stale = "" if states == {"current"} else ", evidence stale" if states == {"stale"} else ", some evidence stale"
            return "%d urgent incident%s%s" % (len(urgent), "" if len(urgent) == 1 else "s", stale)
        status = text(found["overall_status"])
        if status == "holding" or status == "not-known" and not rows:
            return ""
        return "%d incident%s open" % (len(rows), "" if len(rows) == 1 else "s") if rows else unknown
    except (KeyError, TypeError, ValueError, RecursionError):
        return unknown


def mcp_hint(output):
    """Return (word, line, optional release, optional server name) from a forced
    reader's replies. Keep the two status lines independent of both
    hints and of this machine's clock."""
    try:
        lines = output.split(b"\n")
        if lines.pop() != b"":
            return None
        replies = {}
        for raw in lines:
            message = section(json.loads(raw.decode("utf-8"), object_pairs_hook=unique,
                                         parse_float=finite, parse_constant=refuse))
            ident = message.get("id")
            if (message.get("jsonrpc") != "2.0" or type(ident) is not int
                    or ident not in (1, 2, 3, 4) or ident in replies):
                return None
            if ident != 1 and set(message) == {"jsonrpc", "id", "error"}:
                replies[ident] = message if ident == 4 else {"isError": True}
                continue
            if set(message) != {"jsonrpc", "id", "result"}:
                return None
            replies[ident] = message if ident == 4 else section(message["result"])
        incidents = incident_words(replies.pop(4, None))
        if len(replies) != 3:
            return None
        init = replies[1]
        if init.get("protocolVersion") != PROTOCOL or section(init["serverInfo"]).get("name") != "siteworthy":
            return None
        hint = mcp_status(replies)
        if not hint:
            # An unreadable care answer does not hide an incident which was read.
            return ((incidents + " · unreadable", "", None, None, False)
                    if incidents and incidents != INCIDENTS_UNKNOWN else None)
        if incidents:
            hint = (incidents + " · " + hint[0], hint[1])
        goal = not site_restore_proven(*(replies[i]["structuredContent"] for i in (2, 3)))
        return hint + (meta_release(init), server_label(replies), goal)
    except (KeyError, ValueError, RecursionError):
        return None


def forced_reader(output):
    """The initialize result of a forced reader's output, or None. Its key's end
    date counts even when the reports after it cannot be read."""
    try:
        message = section(json.loads(output.split(b"\n", 1)[0].decode("utf-8"), object_pairs_hook=unique,
                                     parse_float=finite, parse_constant=refuse))
        init = section(message["result"]) if message.get("id") == 1 else {}
        return init if section(init["serverInfo"]).get("name") == "siteworthy" else None
    except (KeyError, ValueError, RecursionError):
        return None


def care_agrees(scope, status, summary):
    # Care evaluation is a different clock from inventory capture. The two
    # care projections copy the very same instant, including fractional seconds.
    times = [text(view["evaluated_at"]) for view in (status, summary) if "evaluated_at" in view]
    if times and times[0] != times[-1]:
        return False
    evaluated = reader_timestamp(times[0]) if times else None
    if scope is not None:
        for name in ("site", "installation"):
            key = "caller_asserted_" + name
            if key in summary and summary[key] != scope["untrusted_" + name + "_ref"]:
                return False
    for item in summary["expectations"]:
        age = count(item["age_seconds"], 2 ** 63 - 1) if "age_seconds" in item else None
        if "observed_completed_at" in item:
            # Compare the entire UTC instant before checking the reader's
            # whole-second age. Native cycles subtract Unix seconds.
            completed = reader_timestamp(item["observed_completed_at"])
            if evaluated is None or completed > evaluated:
                return False
            elapsed = evaluated[0] - completed[0]
            seconds = elapsed.days * 86400 + elapsed.seconds
            if age is not None and age != seconds:
                return False
            age = seconds
        if "within_seconds" in item:
            limit = count(item["within_seconds"], 2 ** 63 - 1)
            if not limit or (age is not None and age > limit):
                return False
    return True


def receipt_refused(reason):
    # Older readers do not all give successful walks the same reason.
    return (text(reason) in ("clock-regression", "canceled", "resource-policy",
                             "selected-site-log-unverifiable", "recorded-failed")
            or (reason.startswith("selected-log-") and reason != "selected-log-verified"))


def receipt_agrees(source, log, expectations):
    # Readers before care_source exposed the log directly. Later readers
    # reference its one verified head, not each expectation's older receipt.
    reference = None
    if source is not None:
        refs = source.get("references")
        if receipt_refused(source["reason"]) or type(refs) is not list or len(refs) != 1:
            return False
        reference = section(refs[0])
        if not text(reference["receipt_id"]).strip() or ("log" in reference and not text(reference["log"]).strip()):
            return False
    if log is None:
        return True
    if section(log).get("availability") != "verified" or receipt_refused(log.get("reason", "")):
        return False
    if "count" in log:
        total = count(log["count"], 2 ** 64 - 1)
        if not total:
            return False
        head = log.get("head", reference["receipt_id"] if reference else None)
        for item in expectations:
            if "receipt_sequence" in item:
                sequence = count(item["receipt_sequence"], total)
                if not sequence or (sequence == total and head is not None and item.get("receipt_id", head) != head):
                    return False
    for field, key in (("head", "receipt_id"), ("log", "log")):
        if field in log:
            value = text(log[field])
            if not value.strip() or (reference is not None and value != reference.get(key)):
                return False
    return True


# The reader's own sentence for each server-copy state, word for word
# (internal/mcp/recovery_proof.go). No server text is printed.
SERVER_RESTORE = {
    "verified": "server restore proven",
    "stale": "server restore proof too old",
    "failed": "server restore check failed",
    "unproven": "server restore not proven",
    "unknown": "server restore not known",
}


def current_proof(stamp, limit, freshness, care):
    """Check dates against this reader's clock, never the member's computer."""
    at = reader_timestamp(stamp)
    # Inventory was read first in the same ten-second exchange. No proof
    # can already have expired then, even if care carries an earlier clock.
    observed, nanos = reader_timestamp(freshness["observed_at"])
    age = (observed - at[0]).total_seconds() + (nanos - at[1]) / 1e9 + snapshot_age(freshness)
    if not -10 <= age <= limit:
        return False
    status = section(care.get("care_status", {}))
    if "evaluated_at" not in status:
        return True
    now, nanos = reader_timestamp(status["evaluated_at"])
    return 0 <= (now - at[0]).total_seconds() + (nanos - at[1]) / 1e9 <= limit


def recovery_sites(freshness, care):
    """The start line and first-week goal must agree on the same evidence.
    Compact answers carry counts alone. Full answers may omit a tail of sites."""
    sites = section(care["recovery_proof"]["sites"])
    snapshot_age(freshness)  # Compact answers have no dated rows to check below.
    total = count(sites["total"], 10 ** 6)
    remaining = {"verified": count(sites["proven"], total), "stale": count(sites.get("stale", 0), total),
                 "failed": count(sites.get("failed", 0), total)}
    remaining["other"] = total - sum(remaining.values())
    scope = selected_scope(freshness, care)
    if type(sites["known"]) is not bool or remaining["other"] < 0 or (scope is not None and total > 1):
        raise ValueError("site restore counts")
    # An unusable clock or proof date invalidates success, not the failure counts.
    current = all(view["reader_clock_status"] == "ok" for view in (freshness, care))
    if "rows" not in sites and "rows_omitted" not in sites:
        return sites, current
    rows = sites["rows"]
    if type(rows) is not list or not rows or len(rows) + count(sites.get("rows_omitted", 0), total) != total:
        raise ValueError("site restore rows")
    for row in rows:
        state = text(section(row)["state"])
        site = text(row["untrusted_site_id"])
        if state not in SERVER_RESTORE or not site or (scope is not None and site != scope["untrusted_site_ref"]):
            raise ValueError("site restore scope")
        key = state if state in remaining else "other"
        remaining[key] -= 1
        if remaining[key] < 0:
            raise ValueError("site restore count contradicted by a row")
        if state == "verified" and current:
            try:
                limit = count(row["max_age_seconds"], 2 ** 63 - 1)
                current = limit > 0 and current_proof(row["last_proven_at"], limit, freshness, care)
            except (KeyError, ValueError, TypeError):
                current = False
    return sites, current


def recovery_words(freshness, care):
    """The reader's one recovery answer in fixed words, or None when it gave none
    this hint understands. The server copy and the sites are separate claims."""
    try:
        proof = section(care["recovery_proof"])
        server = text(section(proof["server"])["state"]) if "server" in proof else None
        try:
            sites, current = recovery_sites(freshness, care)
        except (KeyError, ValueError, TypeError):
            # Bad site rows cannot clear a separately reported server warning.
            if server is None or server == "verified":
                return None
            return SERVER_RESTORE[server] + "; site restores not known"
        if not current and server == "verified":
            server = None
        words = "site restores not known"
        if sites["known"]:
            if current:
                words = "%d of %d site restores proven" % (sites["proven"], sites["total"])
            for key, word in (("stale", "too old"), ("failed", "failed")):
                if sites.get(key, 0):
                    words += ", %d %s" % (sites[key], word)
        if server is not None:
            words = SERVER_RESTORE[server] + "; " + words
        return words
    except (KeyError, ValueError, TypeError):
        return None


def site_restore_proven(freshness, care):
    """True when this snapshot is current and proves one site's restore (#987).
    The reader's recovery answer decides when it knows the sites. Only without
    one can an app count: it has a fresh backup on these servers and a passed
    restore test that is not old. Anything unknown never meets the goal."""
    try:
        freshness, care = section(freshness), section(care)
        if freshness["stale"] is not False or not (collected(freshness) and collected(care)):
            return False
        if "recovery_proof" in care:
            sites, current = recovery_sites(freshness, care)
            if sites["known"]:
                return current and sites["proven"] > 0
        if selected_scope(freshness, care) is not None:
            return False  # A selected-site reader never supplies host app backups.
        backups = section(care["app_backups"])
        return (backups["available"] is True and backups["stale"] is False
                and any(app_restore_proven(app, freshness, care) for app in backups["listed"]))
    except (KeyError, ValueError, TypeError):
        return False


def app_restore_proven(app, freshness, care):
    """The reader's own rule for a proven app, on an app it still backs up. A
    row keeps its last results while a run is in progress. The reader leaves out
    a mark that is false."""
    try:
        test = section(section(app)["last_restore_test"])
        return (app["state"] == "fresh" and test["state"] == "passed"
                and all(test.get(mark, False) is False for mark in ("older_than_90_days", "age_unknown"))
                and current_proof(app["last_backup_at"], 30 * 3600, freshness, care)
                and current_proof(test["tested_at"], 90 * 86400, freshness, care))
    except (KeyError, ValueError, TypeError):
        return False  # Another app may still have a complete result.


def mcp_status(replies):
    """Read the two observations independently of the optional release hint."""
    try:
        data = []
        for ident in (2, 3):
            if replies[ident].get("isError", False) is not False:
                return None
            data.append(section(replies[ident]["structuredContent"]))
        freshness, care = data
        stale = freshness["stale"]
        age = snapshot_age(freshness)
        status = section(care["care_status"])
        availability = text(status["availability"])
        expected = count(status["expectations"], 10 ** 6)
        fresh = count(status["fresh_success"], expected)
        if not same_snapshot(freshness, care, availability == "not_configured"):
            return None
        # One snapshot sends the same failed checks on both reads.
        if freshness.get("failures") != care.get("failures"):
            return None
        if availability == "not_configured" and expected == 0 and partial_inventory(freshness, care):
            return "needs attention", ("partial snapshot " + human_age(age)
                                       + " · containerd comparison refused · care not declared")
        clock = collected(freshness) & collected(care)
        if availability == "not_configured":
            # Not declared means nothing declared: any expectation beside it
            # is a payload this hint does not understand.
            if expected != 0 or care.get("care_expectations") is not None or care.get("care_source") is not None:
                return None
            word, care_words = "inventory only", "care not declared"
        else:
            summary = care.get("care_expectations")
            summary = {} if summary is None else section(summary)
            source = care.get("care_source")
            nested = summary.get("source")
            if source is None:
                source = nested
            elif nested is not None and source != nested:
                # Both fields project the same selection, including its receipts.
                return None
            states = summary.get("expectations", [])
            if type(states) is not list:
                return None
            states = [text(section(item)["state"]) for item in states]
            # Source integrity is the source's availability alone; a native
            # cycle's reason says whether its outcome passed, as in the mod.
            passed = True
            if source is None:
                verified = text(status.get("log_availability", "")) == "verified"
            else:
                source = section(source)
                kind, reason = text(source["kind"]), text(source["reason"])
                if kind not in ("native-cycle", "receipt-log", "club-records"):
                    return None
                verified = text(source["availability"]) == "verified"
                # A source that recorded a failure never passes, whatever its
                # kind (the mod's careOutcomeWord says failed for it).
                passed = reason != "recorded-failed" and (
                    kind != "native-cycle" or reason == "verified-selected-bundles")
            care_ok = (availability == "ok" and verified and passed
                       and expected > 0 and fresh == expected
                       and len(states) == expected
                       and all(state == "fresh-success" for state in states))
            if care_ok and not care_agrees(care.get("evidence_scope"), status, summary):
                return None
            # A receipt-backed success cannot contradict either log view.
            # Native care carries its own evidence instead of a receipt log.
            if care_ok and (source is None or source["kind"] == "receipt-log"):
                if (("log_availability" in status and status["log_availability"] != "verified")
                        or not receipt_agrees(source, care.get("receipt_log"), summary["expectations"])):
                    return None
            word = "care ok" if care_ok else "needs attention"
            # A Club server's own records are read, never verified: nobody signs them.
            if source is not None and source["kind"] == "club-records":
                evidence = "server records " + ("read, not signed" if verified else "not read")
            else:
                evidence = "source integrity " + ("verified" if verified else "not verified")
            care_words = "care %d of %d fresh · %s" % (fresh, expected, evidence)
    except (KeyError, ValueError, RecursionError):
        return None
    if not clock or stale:
        word = "needs attention"
    if not clock:
        snapshot = "age not established (reader clock)"
    elif stale:
        snapshot = "stale"
    else:
        snapshot = human_age(age)
    line = "snapshot " + snapshot + " · " + care_words
    # The checks that were not read are always said, and are never a pass.
    unread = len(open_failures(freshness))
    unread_words = " · %d check%s not read" % (unread, "" if unread == 1 else "s") if unread else ""
    if unread:
        word = "needs attention"
    recovery = recovery_words(freshness, care)
    if recovery:
        detail = line + " · " + recovery
        if not printable(detail + unread_words) and "site restores not known," in recovery:
            # Keep the server warning even when the site counts will not fit.
            detail = line + " · " + recovery.partition(",")[0]
        if printable(detail + unread_words):
            line = detail
    line += unread_words
    return word, line


def printable(line):
    return (len(line) <= 160
            and all(ord(char) >= 0x20 and ord(char) != 0x7f for char in line))


def exchange(argv, requests, partial=False, seconds=10, limit=65536):
    """Write requests to one ssh session, close its stdin and read its stdout
    within the deadline and output limit. Returns (exit, output, failure):
    failure is None, "start" (ssh did not start), "deadline", "network",
    "limit" or "read"; after a failure the output is empty and the exit 255,
    except that partial keeps the whole lines which came before the deadline."""
    output = b""
    stderr_buf = bytearray()
    code = 255
    failure = None
    # Bound both elapsed time and bytes; never inherit or replay SSH stderr.
    deadline = time.monotonic() + seconds
    for signum in (signal.SIGTERM, signal.SIGHUP):
        signal.signal(signum, interrupted)
    try:
        # A new session puts ssh and anything it starts (ProxyCommand, a forked
        # child) in one process group the deadline can kill as a whole.
        with subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, start_new_session=True) as process:
            try:
                # Far below any pipe's capacity, so this write cannot block. A
                # server that ran `status` and already exited closed the pipe:
                # that is not a failure.
                try:
                    os.write(process.stdin.fileno(), requests)
                except BrokenPipeError:
                    pass
                process.stdin.close()
                with selectors.DefaultSelector() as selector:
                    selector.register(process.stdout, selectors.EVENT_READ, "stdout")
                    selector.register(process.stderr, selectors.EVENT_READ, "stderr")
                    while selector.get_map():
                        remaining = deadline - time.monotonic()
                        if remaining <= 0:
                            raise subprocess.TimeoutExpired(argv, seconds)
                        events = selector.select(min(remaining, 0.5))
                        # ssh has exited while a group member it started keeps
                        # stdout open: what was read is the report; the member
                        # goes with the group below.
                        if not events and process.poll() is not None:
                            break
                        for key, _ in events:
                            chunk = os.read(key.fd, 4096)
                            if not chunk:
                                selector.unregister(key.fileobj)
                                continue
                            if key.data == "stdout":
                                output += chunk
                                if len(output) > limit:
                                    raise ValueError("output limit")
                            elif len(stderr_buf) < 4096:
                                stderr_buf.extend(chunk[:4096 - len(stderr_buf)])
                code = process.wait(timeout=max(0, deadline - time.monotonic()))
                if code == 255 and stderr_buf:
                    diag = bytes(stderr_buf).lower()
                    if any(fragment in diag for fragment in (b"timed out", b"connection timeout")):
                        output = b""
                        failure = "deadline"
                    elif any(fragment in diag for fragment in (
                            b"no route to host", b"network is unreachable",
                            b"could not resolve hostname", b"connection reset",
                            b"temporary failure in name resolution")):
                        output = b""
                        failure = "network"
            except (OSError, ValueError, subprocess.TimeoutExpired, KeyboardInterrupt) as error:
                kill_group(process)
                process.wait()
                output = (output[:output.rfind(b"\n") + 1]
                          if partial and isinstance(error, subprocess.TimeoutExpired) else b"")
                if isinstance(error, KeyboardInterrupt):
                    raise
                failure = ("deadline" if isinstance(error, subprocess.TimeoutExpired)
                           else "limit" if isinstance(error, ValueError) else "read")
            # The normal path too: nothing ssh started outlives this read.
            kill_group(process)
    except OSError:
        failure = failure or "start"
    return code, output, failure


def status_summary(argv, name=None, update=CLAUDE_UPDATE, waiting=None, session_start=False):
    """Print the Connected lines; return True when the reader answered.
    `waiting` is asked only after ssh refused at once, so the waiting record
    is read only then."""
    # A named connection is shown on the first line, so a person looking
    # after two sites always sees which one this is.
    prefix = "Siteworthy" + (" (" + name + ")" if name else "") + ": "
    code, output, failure = exchange(argv, MCP_REQUESTS, partial=True, limit=4 * 65536)
    words = {0: "ok", 1: "unreadable", 2: "misconfigured",
             3: "needs attention", 4: "busy"}
    report = output.split(b"\n", 1)[0] == STATUS_HEADER
    # A slow incident_list must not discard the replies which came before it.
    answered = not report and (code == 0 or failure == "deadline")
    hint = mcp_hint(output) if answered else None
    init = forced_reader(output) if answered else None
    if init:
        keep_key_day(name, meta_key_day(init))
    warning = key_warning(meta_key_day(init))
    if hint:
        print(prefix + hint[0])
        if printable(hint[1]) and MCP_LINE.fullmatch(hint[1]):
            print(hint[1])
        if warning:
            print(prefix + warning)
        # SessionStart can offer a private-kit update without another read. Preserve
        # the forced reader's exact --summary lines for the Hermes morning check.
        if session_start:
            if hint[3]:
                print('Reader reports server label "' + hint[3] + '".')
            if hint[4]:
                print(FIRST_WEEK_GOAL)
            note = older_note(hint[2], update) or behind_note(hint[2], argv)
            if note:
                print(note)
        return True
    word = words.get(code, "unreachable")
    if code in words and not report:
        word = "unreadable"
    if word == "unreachable":
        # Exit 255 can also mean a host key mismatch or a network failure.
        # The record says only that setup did not confirm access.
        passed = key_passed(name)
        if code == 255 and failure is None and passed:
            print(prefix + passed)
        elif code == 255 and failure is None and waiting is not None and waiting():
            print(prefix + WAITING)
        else:
            print(prefix + word)
            print(UNREACHABLE_NEXT)
            if passed:
                print(prefix + passed)
        if passed:
            print(KEY_RENEW)
        return False
    print(prefix + word)
    if warning:
        print(prefix + warning)
    if report and code in words:
        # The report's second line is the Summary title and its third the
        # Summary line; only that third line is considered, so a matching
        # shape anywhere else in the report cannot stand in for it.
        lines = output.decode("utf-8", errors="replace").split("\n")
        line = lines[2] if len(lines) > 2 and lines[1] == "Summary" else ""
        if printable(line) and SUMMARY_LINE.fullmatch(line):
            print(line)
        # The report's last section, when the server runs from an installed
        # release, is "Release" and one "Installed release: N" line.
        release = RELEASE_LINE.fullmatch(lines[-2]) if len(lines) > 3 and lines[-3] == "Release" and lines[-1] == "" else None
        if release:
            release = int(release.group(1))
            note = older_note(release, update) or behind_note(release, argv)
            if note:
                print(note)
    return True


def handshake(output):
    """Return the verdict for exactly two replies, to initialize (id 1) and
    tools/list (id 2), or None when the output is not a Siteworthy server's.
    A connected verdict comes with the installed release and the reader key's
    end date the server reports (or None). Only the version label and those
    two are taken from the server, and the label only when it matches VERSION."""
    try:
        lines = output.split(b"\n")
        if lines.pop() != b"":
            return None
        replies = {}
        for raw in lines:
            message = section(json.loads(raw.decode("utf-8"), object_pairs_hook=unique,
                                         parse_float=finite, parse_constant=refuse))
            ident = message.get("id")
            if (set(message) not in ({"jsonrpc", "id", "result"}, {"jsonrpc", "id", "error"})
                    or message["jsonrpc"] != "2.0" or type(ident) is not int
                    or ident not in (1, 2) or ident in replies):
                return None
            replies[ident] = message
        if len(replies) != 2:
            return None
        init = section(replies[1]["result"])
        server = section(init["serverInfo"])
        if (init.get("protocolVersion") != PROTOCOL or server.get("name") != "siteworthy"
                or type(server.get("version")) is not str):
            return None
    except (KeyError, ValueError, RecursionError):
        return None
    try:
        tools = section(replies[2]["result"])["tools"]
        if type(tools) is not list or [text(section(tool).get("name")) for tool in tools] != CHECK_TOOLS:
            return "not connected: tool list differs"
    except (KeyError, ValueError):
        return "not connected: tool list differs"
    version = server["version"]
    if not VERSION.fullmatch(version):
        version = "(version not shown)"
    return "connected · siteworthy " + version + " · protocol " + PROTOCOL, meta_release(init), meta_key_day(init)


def named(verdict, name):
    # "connected …" or "not connected: …", naming a named connection.
    return verdict.replace("connected", "connected to " + name, 1) if name else verdict


def check(argv, name=None):
    """Print one closed verdict line for the handshake and return its exit."""
    code, output, failure = exchange(argv, CHECK_REQUESTS)
    if failure == "start":
        verdict = "not connected: cannot start ssh"
    elif failure == "deadline":
        verdict = "not connected: no answer within 10 s (unreachable or stalled)"
    elif failure == "network":
        verdict = "not connected: network unreachable or host could not be resolved"
    elif failure == "limit":
        verdict = "not connected: not a Siteworthy server"
    elif code == 255:
        # ssh exits 255 for an untrusted host key, a refused login and an
        # unreachable host alike, and its stderr is never read: one reason.
        # Only the kept end date can say more.
        verdict = "not connected: " + (key_passed(name)
                                       or "SSH failed (host key not trusted, SSH refused or unreachable)")
    elif code != 0:
        verdict = "not connected: not a Siteworthy server"
    else:
        verdict = handshake(output) or "not connected: not a Siteworthy server"
    verdict, release, key_end = verdict if type(verdict) is tuple else (verdict, None, None)
    print(named(verdict, name))
    if verdict.startswith("connected "):
        keep_key_day(name, key_end)
        warning = key_warning(key_end)
        if warning:
            print("Siteworthy: " + warning)
    elif code == 255 and failure is None and key_passed(name):
        print(KEY_RENEW)
    for client, update in (
        ("Claude Code", CLAUDE_UPDATE),
        ("ChatGPT or Codex", CODEX_UPDATE),
        ("Antigravity", ANTIGRAVITY_UPDATE),
        ("Gemini CLI", GEMINI_UPDATE),
        ("Cursor", CURSOR_UPDATE),
    ):
        note = older_note(release, update)
        if note:
            print("In " + client + ": " + note)
    note = behind_note(release, argv)
    if note:
        print(note)
    return 0 if verdict.startswith("connected ") else 1


def ssh_argv(values, is_summary=False):
    """Build the hardened SSH argv for `siteworthy mcp` or `siteworthy status`."""
    argv = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10",
            "-o", "StrictHostKeyChecking=yes", "-o", "UpdateHostKeys=no",
            "-o", "ServerAliveInterval=15", "-o", "ServerAliveCountMax=2",
            "-o", "ControlMaster=no", "-o", "ControlPath=none",
            "-o", "RemoteCommand=none", "-o", "RequestTTY=no",
            "-o", "ClearAllForwardings=yes", "-o", "PermitLocalCommand=no",
            "--", values["user"] + "@" + values["host"], "siteworthy",
            "status" if is_summary else "mcp", "--state-dir", values["state_dir"]]
    if "invite" in values or (values["host"] == INVITE_HOST and values["user"] in CLUB_ACCOUNTS):
        # Also pin the Club reader to the run-card home. OpenSSH can use
        # the login account's config even when HOME points somewhere else.
        suffix = "-" + values["invite"].split(":")[0] if "invite" in values else ""
        settings = os.path.join(os.environ["HOME"], ".config/siteworthy/ssh-agency-reader" + suffix + ".conf")
        argv[1:1] = ["-F", settings, "-o", "CertificateFile=none"]
    for key in KEYS[3:]:
        if key in LOCAL_KEYS:
            continue
        if key in values and not (is_summary and key == "site_label"):
            argv.extend(["--" + key.replace("_", "-"), values[key]])
    return argv


# Every verb the launcher takes, for --help and for main(), which refuses any
# other: (verb, what follows it, whether it contacts the server, what it does).
SERVER, OTHER = "server", "service"
VERBS = (
    ("Read the server. Nothing here can change it", (
        ("status", "", SERVER, "the first line of a session: what needs attention"),
        ("incidents", "", SERVER, "the open incidents"),
        ("sites", "", SERVER, "each site: care, backup, restore and what is not known"),
        ("receipts", "", SERVER, "the newest receipts"),
        ("--call", "<tool> [--arg key=value]...", SERVER, "one reader tool, as JSON"),
        ("--reader-tools", "", SERVER, "what an agent can ask, with the size of each tool"),
        ("--wait", "<receipt id or check> [--for <minutes>]", SERVER, "return when that receipt is recorded"),
        ("--check", "[connection]", SERVER, "test the connection"),
        ("--summary", "", SERVER, "the same lines as status, for a schedule: always exit 0"),
    )),
    ("Connections on this computer", (
        ("--connections", "", "", "the saved connections"),
        ("--current", "", "", "the connection that the next session uses"),
        ("--use", "<connection>", "", "choose the connection for the next session"),
        ("--server-command", "", "", "print the command that sets up a new server or renews its reader key"),
        ("--existing-server-command", "[name]", "", "the same for a server that already runs sites"),
        ("--no-sudo-server-command", "<name> [address]", "", "the same where your account there has no sudo"),
        ("--server-connect", "[name]", SERVER, "paste the server's reader line, then save and check it"),
        ("--dry-run", "", "", "print the ssh command and do not run it"),
    )),
    ("Membership and the weekly check", (
        ("--sign-in", "", OTHER, "start the Club sign-in"),
        ("--sign-in-finish", "", OTHER, "finish it after you confirm in the browser"),
        ("--membership", "", OTHER, "the membership on this computer"),
        ("--week", "", OTHER, "the saved week of free checks"),
        ("--connect-week", "", OTHER, "link this computer to a week of free checks"),
        ("--daily-email", "<site> <scan time>", OTHER, "ask for the daily check of a scanned site by email"),
    )),
    ("This computer's settings", (
        ("--tools", "", "", "which other site tools the AI clients have"),
        ("--tools-remember", "<id>=no|ask", "", "keep or forget a no to one of them"),
        ("--remember", "<key>=<value>", "", "keep an answer: reads=yes, reads=no or tour=shown"),
        ("--help", "", "", "this text"),
    )),
    ("Used by the plugin", (
        ("--start", "", SERVER, "the start lines of a session"),
        ("--start-hook", "", SERVER, "the start lines, as Claude Code's hook JSON"),
        ("--rejoin-hint", "", "", "one line after an ended membership"),
        ("--claim-rating-line", "", "", "whether to show the rating line"),
        ("--claim-daily-offer", "", "", "whether to offer the daily check"),
    )),
)
READ_VERBS = ("incidents", "sites", "receipts", "--call", "--reader-tools", "--wait")


def show_help():
    import shlex  # the start hook must open no file that only --help needs
    print("Usage: sh " + shlex.quote(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                                "scripts", "siteworthy-mcp")) + " [verb]\n"
          "With no verb it is the MCP server that an AI client starts.\n"
          "* contacts your server, + contacts a Siteworthy service. The others stay on this computer.")
    for title, verbs in VERBS:
        print("\n" + title + ":")
        for verb, rest, contacts, what in verbs:
            mark = {SERVER: "*", OTHER: "+"}.get(contacts, " ")
            print((" " + mark + " " + verb + " " + rest).rstrip() + "\n       " + what)


def main():
    args = sys.argv[1:]
    if args and args[0] not in {verb[0] for _, verbs in VERBS for verb in verbs}:
        fail("unsupported launcher arguments")
    if args == ["--help"]:
        show_help()
        return 0
    if args[:1] and args[0] in READ_VERBS:
        # One read from a terminal is its own module (reads.py), through the
        # same connection, SSH options and forced reader as the MCP server.
        here = os.path.dirname(os.path.abspath(__file__))
        os.execv(sys.executable, [sys.executable, "-I", os.path.join(here, "reads.py")] + args)
    if args == ["status"]:
        return 0 if state_lines(CLAUDE_UPDATE)[0] else 1
    if args in (["--sign-in"], ["--sign-in-finish"], ["--membership"]):
        # Club membership is its own module (membership.py). Nothing in this
        # file reads the membership token: status, check and the MCP session
        # work the same without it.
        here = os.path.dirname(os.path.abspath(__file__))
        os.execv(sys.executable, [sys.executable, "-I", os.path.join(here, "membership.py")] + args)
    if args[:1] in (["--server-command"], ["--existing-server-command"], ["--no-sudo-server-command"], ["--server-connect"]):
        # Setting up a person's new or existing server is its own module (new_server.py).
        here = os.path.dirname(os.path.abspath(__file__))
        os.execv(sys.executable, [sys.executable, "-I", os.path.join(here, "new_server.py")] + args)
    if args[:1] in (["--tools"], ["--tools-remember"]):
        # Which other site tools the AI clients have is its own module
        # (installed_tools.py). It reads client settings, never a connection.
        here = os.path.dirname(os.path.abspath(__file__))
        os.execv(sys.executable, [sys.executable, "-I", os.path.join(here, "installed_tools.py")] + args)
    name = None
    if len(args) == 2 and args[0] in ("--check", "--use"):
        if not NAME.fullmatch(args[1]):
            fail("invalid connection name")
        name = args[1]
    elif args == ["--connections"]:
        try:
            names, selected, incomplete = local_connections()
        except (OSError, Refused, ValueError):
            fail("cannot verify local connections")
        print("Local connections (access not checked)")
        for label in names:
            print("  " + label + (" (next session)" if label == selected else ""))
        if incomplete:
            print("siteworthy-mcp: some local settings could not be verified and were omitted", file=sys.stderr)
            return 1
        return 0
    elif args == ["--current"]:
        # Local selection only. No handshake, settings change or host details.
        try:
            selected = connection().get("name")
        except (OSError, Refused, ValueError):
            fail("cannot verify current connection")
        print("next session: " + (selected or "single connection") + " (local selection only)")
        return 0
    elif args == ["--rejoin-hint"]:
        rejoin_hint()
        return 0
    elif args == ["--claim-rating-line"]:
        claim_line("rating-shown", "show rating line")
        return 0
    elif args == ["--claim-daily-offer"]:
        try:
            week_module().origin()
        except ValueError:
            return 0
        claim_line("daily-offer-shown", "offer daily check", lambda: week_module().marker_directory(week_files))
        return 0
    elif args == ["--connect-week"]:
        return week_module().connect_week(week_files)
    elif args == ["--week"]:
        print(week_module().week_answer(week_module().public_week(week_files, visit=True)))
        return 0
    elif len(args) == 3 and args[0] == "--daily-email":
        return week_module().request_email(week_files, args[1], args[2])
    elif len(args) == 2 and args[0] == "--remember":
        remember(args[1])
        return 0
    elif args not in ([], ["--dry-run"], ["--summary"], ["--start"], ["--start-hook"], ["--check"]):
        fail("unsupported launcher arguments")
    if args[:1] == ["--use"]:
        try:
            use(name)
        except FileNotFoundError:
            fail("no connection file")
        except Refused as refusal:
            fail(str(refusal))
        except (OSError, ValueError, UnicodeError):
            fail(UNSAFE)
        print("current connection: " + name + " (from the next session or MCP server start)")
        return 0
    if args in (["--summary"], ["--start"]):
        start(memory=args == ["--start"])
        return 0
    if args == ["--start-hook"]:
        start_hook()
        return 0
    checking = args[:1] == ["--check"]
    try:
        values = connection(name)
    except FileNotFoundError as missing:
        if checking:
            print(named("not connected: no connection file", getattr(missing, "connection_name", name)))
            return 1
        fail(getattr(missing, "unsafe", UNSAFE))
    except Refused as refusal:
        if checking:
            print(named("not connected: connection file refused (" + str(refusal) + ")",
                        getattr(refusal, "connection_name", name)))
            return 1
        fail(str(refusal))
    except (OSError, ValueError, UnicodeError) as error:
        if checking:
            print(named("not connected: connection file refused (" + UNSAFE + ")",
                        getattr(error, "connection_name", name)))
            return 1
        fail(UNSAFE)
    name = values.get("name")
    argv = ssh_argv(values)
    if sys.argv[1:] == ["--dry-run"]:
        print("\n".join(argv))
    elif checking:
        verdict = check(argv, name)
        if verdict == 0:
            accepted(name)
        return verdict
    else:
        try:
            os.execvp(argv[0], argv)
        except OSError:
            fail("cannot start ssh")


if __name__ == "__main__":
    try:
        status = main()
        sys.stdout.flush()
    except (BrokenPipeError, KeyboardInterrupt):
        # Prevent another broken-pipe error when Python flushes at shutdown.
        with open(os.devnull, "w") as sink:
            os.dup2(sink.fileno(), sys.stdout.fileno())
        sys.exit(2)
    sys.exit(status)
