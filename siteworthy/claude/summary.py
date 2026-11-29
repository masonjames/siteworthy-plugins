import errno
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

KEYS = (
    "host", "user", "state_dir", "receipt_log_dir", "maintenance_case",
    "advisory_dir", "coverage_report", "package_transactions",
    "maintenance_state_dir", "maintenance_plan", "recovery_run_dir",
    "recovery_plan_digest", "care_installation", "care_site",
    "care_backup_within", "care_recovery_within",
    "care_cycle_dir", "care_cycle_request_pin", "care_cycle_checker_key",
    "care_cycle_selection", "site_label",
)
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
))
AGE = r"(?:[0-9]{1,12} s|[0-9]{1,12} min|[0-9]{1,12} h [0-9]{1,12} min|[0-9]{1,12} d [0-9]{1,12} h)"
MCP_LINE = re.compile(
    r"snapshot (?:" + AGE + r"|stale|age not established \(reader clock\)) · care "
    r"(?:not declared|[0-9]{1,7} of [0-9]{1,7} fresh · source integrity (?:verified|not verified))"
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


def connection(name=None):
    """Read the single `connection` file, or with a `connections` directory the
    named file (or the one `current` names). The returned values carry the
    connection's name under "name" in the named form. A refusal or missing
    file after the name is known carries it as `connection_name`."""
    directory = config_directory()
    try:
        try:
            named = private_directory("connections", directory, "connections")
        except FileNotFoundError:
            named = None
        if named is None:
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
                try:
                    raw = private_file(name, named, 65536, "connections/" + name)
                    values = parse(raw)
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


def use(name):
    """Make `current` name a connection that reads cleanly, atomically. It
    starts nothing; the MCP server and summary read `current` when they start."""
    connection(name)
    directory = config_directory()
    temporary = "current.tmp"
    try:
        try:
            os.unlink(temporary, dir_fd=directory)
        except FileNotFoundError:
            pass
        fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                     0o600, dir_fd=directory)
        try:
            os.fchmod(fd, 0o600)
            os.write(fd, (name + "\n").encode("ascii"))
            os.fsync(fd)
        finally:
            os.close(fd)
        os.replace(temporary, "current", src_dir_fd=directory, dst_dir_fd=directory)
        os.fsync(directory)
    finally:
        os.close(directory)


def parse(raw):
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
    values.setdefault("user", "siteworthy")
    return values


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


def collected(data):
    # Collection failures leave the snapshot incomplete: nothing else is read.
    omitted = count(data.get("failures_omitted", 0), 10 ** 6)
    if type(data.get("failures")) is not list or data["failures"] or omitted:
        raise ValueError("collection failure")
    return text(data["reader_clock_status"]) == "ok"


def mcp_hint(output):
    """Return (word, line) from a forced-command reader's three replies, or
    None when the output is not exactly those replies. Only the reader's own
    fields are used, never this machine's clock, and only fixed words and
    numbers reach the line."""
    try:
        lines = output.split(b"\n")
        if lines.pop() != b"":
            return None
        replies = {}
        for raw in lines:
            message = section(json.loads(raw.decode("utf-8"), object_pairs_hook=unique,
                                         parse_float=finite, parse_constant=refuse))
            ident = message.get("id")
            if (set(message) != {"jsonrpc", "id", "result"} or message["jsonrpc"] != "2.0"
                    or type(ident) is not int or ident not in (1, 2, 3) or ident in replies):
                return None
            replies[ident] = section(message["result"])
        if len(replies) != 3:
            return None
        init = replies[1]
        if init.get("protocolVersion") != PROTOCOL or section(init["serverInfo"]).get("name") != "siteworthy":
            return None
        data = []
        for ident in (2, 3):
            if replies[ident].get("isError", False) is not False:
                return None
            data.append(section(replies[ident]["structuredContent"]))
        freshness, care = data
        clock = collected(freshness) & collected(care)
        stale = freshness["stale"]
        age = freshness["age_seconds"]
        if (type(stale) is not bool or type(age) not in (int, float)
                or not 0 <= age <= 10 ** 12):
            return None
        # The reader calls a snapshot stale past a day: an age beyond that
        # with stale false contradicts itself and is not read as fresh.
        if not stale and age > 86400:
            return None
        status = section(care["care_status"])
        availability = text(status["availability"])
        expected = count(status["expectations"], 10 ** 6)
        fresh = count(status["fresh_success"], expected)
        if availability == "not_configured":
            # Not declared means nothing declared: any expectation beside it
            # is a payload this hint does not understand.
            if expected != 0 or care.get("care_expectations") is not None:
                return None
            care_ok, care_words = True, "care not declared"
        else:
            summary = care.get("care_expectations")
            summary = {} if summary is None else section(summary)
            source = care.get("care_source")
            if source is None:
                source = summary.get("source")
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
                if kind not in ("native-cycle", "receipt-log"):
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
            care_words = "care %d of %d fresh · source integrity %s" % (
                fresh, expected, "verified" if verified else "not verified")
    except (KeyError, ValueError, RecursionError):
        return None
    word = "ok" if clock and not stale and care_ok else "needs attention"
    if not clock:
        snapshot = "age not established (reader clock)"
    elif stale:
        snapshot = "stale"
    else:
        snapshot = human_age(age)
    return word, "snapshot " + snapshot + " · " + care_words


def printable(line):
    return (len(line) <= 160
            and all(ord(char) >= 0x20 and ord(char) != 0x7f for char in line))


def exchange(argv, requests):
    """Write requests to one ssh session, close its stdin and read its stdout
    within the deadline and output limit. Returns (exit, output, failure):
    failure is None, "start" (ssh did not start), "deadline", "limit" or
    "read"; after a failure the output is empty and the exit 255."""
    output = b""
    code = 255
    failure = None
    # Bound both elapsed time and bytes; never inherit or replay SSH stderr.
    deadline = time.monotonic() + 10
    for signum in (signal.SIGTERM, signal.SIGHUP):
        signal.signal(signum, interrupted)
    try:
        # A new session puts ssh and anything it starts (ProxyCommand, a forked
        # child) in one process group the deadline can kill as a whole.
        with subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL, start_new_session=True) as process:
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
                    selector.register(process.stdout, selectors.EVENT_READ)
                    while selector.get_map():
                        remaining = deadline - time.monotonic()
                        if remaining <= 0:
                            raise subprocess.TimeoutExpired(argv, 10)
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
                            output += chunk
                            if len(output) > 65536:
                                raise ValueError("output limit")
                code = process.wait(timeout=max(0, deadline - time.monotonic()))
            except (OSError, ValueError, subprocess.TimeoutExpired, KeyboardInterrupt) as error:
                kill_group(process)
                process.wait()
                output = b""
                if isinstance(error, KeyboardInterrupt):
                    raise
                failure = ("deadline" if isinstance(error, subprocess.TimeoutExpired)
                           else "limit" if isinstance(error, ValueError) else "read")
            # The normal path too: nothing ssh started outlives this read.
            kill_group(process)
    except OSError:
        failure = failure or "start"
    return code, output, failure


def status_summary(argv, name=None):
    # A named connection is shown on the first line, so a person looking
    # after two sites always sees which one this is.
    prefix = "Siteworthy" + (" (" + name + ")" if name else "") + ": "
    code, output, _ = exchange(argv, MCP_REQUESTS)
    words = {0: "ok", 1: "unreadable", 2: "misconfigured",
             3: "needs attention", 4: "busy"}
    report = output.split(b"\n", 1)[0] == STATUS_HEADER
    hint = None if report or code != 0 else mcp_hint(output)
    if hint:
        print(prefix + hint[0])
        if printable(hint[1]) and MCP_LINE.fullmatch(hint[1]):
            print(hint[1])
        return
    word = words.get(code, "unreachable")
    if code in words and not report:
        word = "unreadable"
    print(prefix + word)
    if report and code in words:
        # The report's second line is the Summary title and its third the
        # Summary line; only that third line is considered, so a matching
        # shape anywhere else in the report cannot stand in for it.
        lines = output.decode("utf-8", errors="replace").split("\n")
        line = lines[2] if len(lines) > 2 and lines[1] == "Summary" else ""
        if printable(line) and SUMMARY_LINE.fullmatch(line):
            print(line)


def handshake(output):
    """Return the verdict for exactly two replies, to initialize (id 1) and
    tools/list (id 2), or None when the output is not a Siteworthy server's.
    Only the version label is taken from the server, and only when it
    matches VERSION."""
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
    return "connected · siteworthy " + version + " · protocol " + PROTOCOL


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
    elif failure == "limit":
        verdict = "not connected: not a Siteworthy server"
    elif code == 255:
        # ssh exits 255 for an untrusted host key, a refused login and an
        # unreachable host alike, and its stderr is never read: one reason.
        verdict = "not connected: SSH failed (host key not trusted, SSH refused or unreachable)"
    elif code != 0:
        verdict = "not connected: not a Siteworthy server"
    else:
        verdict = handshake(output) or "not connected: not a Siteworthy server"
    print(named(verdict, name))
    return 0 if verdict.startswith("connected ") else 1


def main():
    args = sys.argv[1:]
    name = None
    if len(args) == 2 and args[0] in ("--check", "--use"):
        if not NAME.fullmatch(args[1]):
            fail("invalid connection name")
        name = args[1]
    elif args not in ([], ["--dry-run"], ["--summary"], ["--check"]):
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
    summary = sys.argv[1:] == ["--summary"]
    argv = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10",
            "-o", "StrictHostKeyChecking=yes", "-o", "UpdateHostKeys=no",
            "-o", "ServerAliveInterval=15", "-o", "ServerAliveCountMax=2",
            "-o", "ControlMaster=no", "-o", "ControlPath=none",
            "-o", "RemoteCommand=none", "-o", "RequestTTY=no",
            "-o", "ClearAllForwardings=yes", "-o", "PermitLocalCommand=no",
            "--", values["user"] + "@" + values["host"], "siteworthy",
            "status" if summary else "mcp", "--state-dir", values["state_dir"]]
    for key in KEYS[3:]:
        if key in values and not (summary and key == "site_label"):
            argv.extend(["--" + key.replace("_", "-"), values[key]])
    if sys.argv[1:] == ["--dry-run"]:
        print("\n".join(argv))
    elif summary:
        status_summary(argv, name)
    elif checking:
        return check(argv, name)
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
