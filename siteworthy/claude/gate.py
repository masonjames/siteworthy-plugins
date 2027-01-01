"""Changes on a Club server, through its operator gate, after the person's yes.

  siteworthy-gate setup gate <address> <port> ssh-ed25519 <host key> <account>
  siteworthy-gate --server <address> ...   use that server's gate, on a computer with more than one
  siteworthy-gate chain          check the gate's audit chain against the head kept here
  siteworthy-gate run <name>     ask for a yes, send one named command, show the receipt
  siteworthy-gate redeploy <app>[/<service>] <image now> <new image>   give one Dokploy app another image
  siteworthy-gate care <site>    put a site in care, one approved step at a time (first_site.py)

The gate (docs/operator-gate.md) runs only names its pinned policy lists. A
change goes with the approval key, a hardware security key: sshd accepts it
only with the key's PIN and a touch. `run` reads the yes from the person's own
terminal, so a model cannot give it. The chain is read with the reader key,
whose policy can only read. The head of the chain is kept in
~/.config/siteworthy/gate-head, so a rewrite on the server shows here.
See docs/club-install.md#the-operator-gate.
"""

import base64
import binascii
import hashlib
import importlib.util
import ipaddress
import json
import os
import re
import secrets
import stat
import subprocess
import threading
from contextlib import ExitStack, suppress
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

# The launcher's file rules (claude/summary.py): a 0700 ~/.config/siteworthy
# owned by the user, 0600 regular files, no symlinks, bounded sizes.
sys.dont_write_bytecode = True  # the plugin tree must stay free of __pycache__
_spec = importlib.util.spec_from_file_location("siteworthy_summary", Path(__file__).with_name("summary.py"))
summary = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(summary)

SSH = "ssh"
TTY = "/dev/tty"
GATE_FILE = "gate"  # the first gate's files; those of another server's gate end in @<address>
HEAD_FILE = "gate-head"
TOUCH_FILE = "approval-touch-id"
KNOWN_HOSTS = "known_hosts-club-gate"
HOST_ALIAS = "siteworthy-club-gate"
APPROVAL_KEY = ".ssh/siteworthy_club_approval"
READER_KEY = ".ssh/siteworthy_agency_reader_ed25519"
EXPORT = "audit-export"
REDEPLOY = "app-redeploy"
IMAGE = re.compile(r"[a-z0-9][A-Za-z0-9._:/@-]{0,511}")
NAME = re.compile(r"[a-z]([a-z0-9-]{0,62}[a-z0-9])?")
ACCOUNT = re.compile(r"[a-z][a-z0-9_-]{0,31}")
HEX = re.compile(r"[0-9a-f]{64}")
ZERO = "0" * 64
MAX_LOG = 64 << 20
MAX_LINE = 4096
FIELDS = ("version", "seq", "prev_sha256", "at", "host", "phase", "name", "request_sha256", "policy_sha256",
          "reason", "exit_code", "duration_ms", "uid")
REASONS = ("no-command", "command-not-named", "command-not-allowed", "policy-unreadable", "policy-pin-mismatch",
           "policy-invalid", "policy-expired", "stopped", "stop-unreadable", "busy", "audit-unavailable",
           "audit-log-full", "request-missing", "request-invalid", "request-unsigned", "request-other-server",
           "request-expired", "request-replayed", "request-field-unknown", "request-field-missing",
           "request-field-invalid", "request-unavailable")
# Signed requests (operator_gate_request.go): signed here with the approval key,
# after the person's yes, never through ssh-agent.
KEYGEN = "ssh-keygen"
REQUEST_VERSION = "siteworthy-club-request-v1"
REQUEST_VERSION_V2 = "siteworthy-club-request-v2"  # v1 and the client that drafted it
REQUEST_NAMESPACE = "siteworthy-club-request-v1"
REQUEST_MINUTES = 10
REQUEST_MAX = 192 << 10
FIELD = re.compile(r"[a-z][a-z0-9_]{0,31}")
# What a client says about itself, as the gate takes it (sessionactivity.Label).
# Only a label: it is shown, signed and kept, and never decides anything.
LABEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9 ._()/+-]{0,47}")
TOKEN = re.compile(r"[A-Za-z0-9]{24}|(?=[A-Za-z]*[0-9])[A-Za-z0-9]{16}")  # too long for a word: maybe a secret
WARNING = ("WARNING: the gate's audit record on the server no longer continues the record kept on this "
           "computer (entry {seq}, {sha}). Someone or something rewrote or cut it. Do not trust changes made "
           "since then. Ask in the members' channel before you change anything else.")


class Broken(Exception):
    """The exported chain is not a well-formed operator-audit-v1 chain."""


class Failed(Exception):
    """One fixed message for the person, without remote text."""


# --- The chain ---------------------------------------------------------------

def lines_of(data):
    if len(data) > MAX_LOG:
        raise Broken("over 64 MiB")
    if data and not data.endswith(b"\n"):
        raise Broken("no final newline")
    return data.split(b"\n")[:-1] if data else []


def check_chain(data):
    """The records of an exported chain, after checking every sequence and link."""
    records, previous = [], ZERO
    for number, line in enumerate(lines_of(data), 1):
        if len(line) > MAX_LINE:
            raise Broken(f"line {number} is too long")
        try:
            record = json.loads(line, object_pairs_hook=lambda pairs: pairs)
        except ValueError:
            raise Broken(f"line {number} is not JSON") from None
        if not isinstance(record, list) or tuple(key for key, _ in record) != FIELDS:
            raise Broken(f"line {number} has other fields")
        record = dict(record)
        if record["version"] != "operator-audit-v1" or record["seq"] != number or record["prev_sha256"] != previous:
            raise Broken(f"line {number} does not continue line {number - 1}")
        if not isinstance(record["name"], str) or not isinstance(record["exit_code"], int):
            raise Broken(f"line {number} has a field of the wrong type")
        records.append(record)
        previous = hashlib.sha256(line).hexdigest()
    return records


def head_of(data):
    lines = lines_of(data)
    return (len(lines), hashlib.sha256(lines[-1]).hexdigest()) if lines else (0, ZERO)


def extends(data, head):
    """True when the chain still holds the kept head at its place."""
    seq, sha = head
    lines = lines_of(data)
    return seq == 0 or (len(lines) >= seq and hashlib.sha256(lines[seq - 1]).hexdigest() == sha)


# --- Files on this computer ----------------------------------------------------

def home():
    value = os.environ.get("HOME", "")
    if not os.path.isabs(value):
        raise summary.Refused(summary.UNSAFE + ": HOME is not an absolute path")
    return Path(value)


def read_private(name, limit=65536):
    """One of our files in ~/.config/siteworthy, or None if it is not there."""
    try:
        directory = summary.config_directory()
    except FileNotFoundError:
        return None
    try:
        return summary.private_file(name, directory, limit, name)
    except FileNotFoundError:
        return None
    finally:
        os.close(directory)


def write_private(name, data):
    """Replace one of our files atomically, 0600, under the launcher's rules."""
    config = home() / ".config" / "siteworthy"
    if not os.path.lexists(config):
        os.makedirs(config.parent, exist_ok=True)
        os.mkdir(config, 0o700)
    directory = summary.config_directory()
    temporary = "." + name + ".tmp"
    try:
        try:
            os.unlink(temporary, dir_fd=directory)
        except FileNotFoundError:
            pass
        fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=directory)
        try:
            os.fchmod(fd, 0o600)
            os.write(fd, data)
            os.fsync(fd)
        finally:
            os.close(fd)
        os.replace(temporary, name, src_dir_fd=directory, dst_dir_fd=directory)
        os.fsync(directory)
    finally:
        os.close(directory)


def places():
    """The end of each kept gate's file names: "" for the first one, then @<address>."""
    try:
        directory = summary.config_directory()
    except FileNotFoundError:
        return []
    try:
        names = os.listdir(directory)
    finally:
        os.close(directory)
    ends = [name[len(GATE_FILE):] for name in names if name == GATE_FILE or name.startswith(GATE_FILE + "@")]
    return sorted(at for at in ends if not at or address(at[1:]))


def gates():
    """(every gate that this computer keeps, what is wrong with each file that can't be used). One bad
    file stops only its own server."""
    found, wrong = [], []
    for at in places():
        try:
            found.append(read_gate(at))
        except (Failed, summary.Refused) as problem:
            wrong.append(problem)
    if len({g["host"] for g in found}) != len(found):
        raise Failed("two gate files on this computer name the same server; run setup again")
    return found, wrong


def reaches(argv):
    """The address that this connection's ssh goes to, read from its own settings. Contacts nobody."""
    try:
        end = argv.index("--") + 2
        out = subprocess.run([argv[0], "-G", *argv[1:end]], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                             stderr=subprocess.DEVNULL, timeout=5)
    except (ValueError, OSError, subprocess.TimeoutExpired):
        return None
    for line in out.stdout.decode("utf-8", errors="replace").splitlines():
        key, _, value = line.partition(" ")
        if key == "hostname":
            return value.strip()
    return None


def gate_values(host=None):
    """The gate of the server at this address. Without one: the only gate, or with more than one the
    gate of the server that this computer is connected to. It never guesses between two servers."""
    found, wrong = gates()
    if not found and not wrong:
        raise Failed("no gate on this computer yet. Verify the installer's gate line locally. "
                     "Use it with siteworthy-gate setup on this computer. Do not paste it in chat.")
    if host is None and len(found) == 1 and not wrong:
        return found[0]
    if host is None:
        try:
            host = reaches(summary.ssh_argv(summary.connection()))
        except (OSError, summary.Refused, ValueError):
            host = None
    for values in found:
        if values["host"] == host:
            return values
    if wrong:
        raise wrong[0]
    raise Failed("this computer has no gate for this server. It has one for " + ", ".join(g["host"] for g in found)
                 + ". Connect to that server, or name it: siteworthy-gate --server <address> <command>")


def read_gate(at):
    raw = read_private(GATE_FILE + at)
    if raw is None:
        raise Failed("the gate file is not one this plugin wrote; run setup again")
    values = {}
    for line in raw.decode("ascii", errors="replace").splitlines():
        key, separator, value = line.partition("=")
        if not separator or key not in ("host", "port", "user") or key in values:
            raise Failed("the gate file is not one this plugin wrote; run setup again")
        values[key] = value
    if set(values) != {"host", "port", "user"} or not address(values["host"]) or not port(values["port"]) \
            or not ACCOUNT.fullmatch(values["user"]):
        raise Failed("the gate file is not one this plugin wrote; run setup again")
    if at not in ("", "@" + values["host"]):
        raise Failed("the gate file is not one this plugin wrote; run setup again")
    values["at"] = at
    return values


def address(value):
    try:
        return str(ipaddress.ip_address(value)) == value
    except ValueError:
        return False


def port(value):
    return value.isdigit() and 1 <= int(value) <= 65535 and str(int(value)) == value


def kept_head(values):
    raw = read_private(HEAD_FILE + values["at"], 4096)
    if raw is None:
        return None
    words = raw.decode("ascii", errors="replace").split()
    if len(words) != 2 or not words[0].isdigit() or not HEX.fullmatch(words[1]):
        raise Failed("the kept chain head is damaged; do not replace it by hand, ask in the members' channel")
    return int(words[0]), words[1]


# --- The gate ----------------------------------------------------------------

def ssh_argv(values, key, name, batch, stdin=False):
    config = home() / ".config" / "siteworthy"
    return [SSH, "-F", "none", "-T", *([] if stdin else ["-n"]), "-i", str(home() / key),
            "-o", "IdentitiesOnly=yes", "-o", "IdentityAgent=none",
            # Only the key signs in. A server that could ask for a password would write that prompt itself.
            "-o", "PreferredAuthentications=publickey", "-o", "PasswordAuthentication=no",
            "-o", "KbdInteractiveAuthentication=no", "-o", f"BatchMode={'yes' if batch else 'no'}",
            "-o", "StrictHostKeyChecking=yes", "-o", f"UserKnownHostsFile={config / (KNOWN_HOSTS + values['at'])}",
            "-o", "GlobalKnownHostsFile=/dev/null", "-o", f"HostKeyAlias={HOST_ALIAS}", "-o", "UpdateHostKeys=no",
            "-o", "ConnectTimeout=10", "-o", "ServerAliveInterval=15", "-o", "ServerAliveCountMax=4",
            "-o", "ControlMaster=no", "-o", "ControlPath=none", "-o", "ClearAllForwardings=yes",
            "-o", "ForwardAgent=no", "-o", "PermitLocalCommand=no", "-o", "RequestTTY=no",
            "-o", "RemoteCommand=none", "-p", values["port"], "-l", values["user"], "--", values["host"], name]


def gate_answer(stderr, name):
    """('ran', exit, seq) or ('refused', reason, None) from the gate's own last line, or None."""
    lines = stderr.rstrip(b"\n").split(b"\n")
    last = lines[-1].decode("ascii", errors="replace") if lines else ""
    ran = re.fullmatch(r"siteworthy: operator-gate: ran " + re.escape(name) + r" exit (-?[0-9]{1,3}) seq ([0-9]{1,12})",
                       last)
    if ran:
        return "ran", int(ran.group(1)), int(ran.group(2))
    for line in lines:
        text = line.decode("ascii", errors="replace")
        reason = text[len("siteworthy: operator-gate: refused: "):]
        if text.startswith("siteworthy: operator-gate: refused: ") and reason in REASONS:
            return "refused", reason, None
    return None


def export(values):
    """The whole chain, read with the reader key, checked, ending at this export's own record."""
    try:
        result = subprocess.run(ssh_argv(values, READER_KEY, EXPORT, True), stdin=subprocess.DEVNULL,
                                capture_output=True, timeout=120)
    except (OSError, subprocess.TimeoutExpired):
        raise Failed("could not read the gate's record (no answer)") from None
    if result.returncode == 255:
        # The gate takes the reader key until the same day as the reader does.
        try:
            passed = summary.key_passed(summary.connection().get("name"))
        except (OSError, summary.Refused, ValueError):
            passed = None
        if passed:
            raise Failed(f"could not read the gate's record: {passed} {summary.KEY_RENEW}")
        raise Failed("could not reach the gate (host key not trusted, SSH refused or unreachable)")
    answer = gate_answer(result.stderr, EXPORT)
    if result.returncode != 0 or not answer or answer[0] != "ran":
        reason = answer[1] if answer and answer[0] == "refused" else f"exit {result.returncode}"
        raise Failed(f"the gate did not export its record ({reason})")
    records = check_chain(result.stdout)
    if not records or (records[-1]["name"], records[-1]["phase"]) != (EXPORT, "started"):
        raise Broken("the export does not end at its own record")
    return result.stdout, records


def custody(values):
    """Export, compare with the kept head and keep the new one. (data, records, warning or None)."""
    data, records = export(values)
    kept = kept_head(values)
    if kept is not None and not extends(data, kept):
        return data, records, WARNING.format(seq=kept[0], sha=kept[1][:12])
    seq, sha = head_of(data)
    write_private(HEAD_FILE + values["at"], f"{seq} {sha}\n".encode())
    return data, records, None


# --- Commands ----------------------------------------------------------------

def setup(words):
    if len(words) != 6 or words[0] != "gate" or not address(words[1]) or not port(words[2]) \
            or words[3] != "ssh-ed25519" or not ACCOUNT.fullmatch(words[5]):
        raise Failed("give the gate line exactly as the install printed it: gate <address> <port> ssh-ed25519 "
                     "<key> <account>")
    try:
        blob = base64.b64decode(words[4], validate=True)
    except (binascii.Error, ValueError):
        blob = b""
    if len(words[4]) != 68 or blob[:19] != b"\x00\x00\x00\x0bssh-ed25519\x00\x00\x00\x20" or len(blob) != 51:
        raise Failed("the gate line's host key is not one ssh-ed25519 key")
    known = f"{HOST_ALIAS} ssh-ed25519 {words[4]}\n".encode()
    # The same key is the same server, also at a new address. Another key at a new address is another server.
    kept = places()
    hosts = {at: at[1:] for at in kept if at}
    same = []
    for at in kept:
        with suppress(Failed, summary.Refused):  # setup is how a bad file is repaired
            hosts[at] = read_gate(at)["host"]
        with suppress(summary.Refused):
            same += [at] if read_private(KNOWN_HOSTS + at) == known else []
    at = same[0] if same else None
    if at is None:
        if "" in kept and "" not in hosts and read_private(KNOWN_HOSTS) is not None:
            # Its address can't be read, so this could be the same server with another key.
            raise Failed("~/.config/siteworthy/" + GATE_FILE + " can't be used. Run setup with that server's own gate line first")
        at = next((a for a, host in hosts.items() if host == words[1]), "@" + words[1] if hosts else "")
        if read_private(KNOWN_HOSTS + at) not in (None, known):
            raise Failed("this computer already trusts another host key for the gate; check with the server "
                         "before you replace ~/.config/siteworthy/" + KNOWN_HOSTS + at)
    elif at not in ("", "@" + words[1]) or words[1] in [host for a, host in hosts.items() if a != at]:
        raise Failed("this computer keeps this server's gate at another address, or another gate at this address. Check "
                     "with the server. Then remove the files in ~/.config/siteworthy that end in " + (at or "@" + words[1])
                     + " and run setup again")
    write_private(KNOWN_HOSTS + at, known)
    write_private(GATE_FILE + at, f"host={words[1]}\nport={words[2]}\nuser={words[5]}\n".encode())
    print(f"gate saved: {words[1]} port {words[2]}. Run `siteworthy-gate chain` to keep its record's head here.")
    return 0


def chain(host=None):
    values = gate_values(host)
    _, records, warning = custody(values)
    if warning:
        print(warning)
        return 3
    print(f"gate record ok: {len(records)} entries; the head is kept on this computer.")
    return 0


def ask(name, host, word=None):
    """The person's yes, typed in their own terminal, or False. With word, they type that instead."""
    word = word or f"yes {name}"
    try:
        fd = os.open(TTY, os.O_RDWR | os.O_NOCTTY)
    except OSError:
        raise Failed("run this command yourself, in your own terminal: a yes cannot come from anywhere else") \
            from None
    with os.fdopen(fd, "r+b", buffering=0) as terminal:
        if not os.isatty(fd):
            raise Failed("run this command yourself, in your own terminal: a yes cannot come from anywhere else")
        terminal.write(f"Figaro asks to run `{name}` on {host} through the operator gate.\n"
                       f"Type `{word}` and Return to approve. Anything else cancels.\n> ".encode())
        answer = b""
        while not answer.endswith(b"\n") and len(answer) < 256:
            chunk = terminal.read(1)
            if not chunk:
                break
            answer += chunk
    return answer.rstrip(b"\r\n") == word.encode()


def receipt(records, name, seq, host, signed=b"", drafter=None):
    """The gate's own finished record for this run, from the checked chain. It names
    the drafter only when its hash is that of the request signed here."""
    found = [r for r in records if r["seq"] == seq and r["name"] == name and r["phase"] == "finished"]
    if not found:
        return None
    r = found[0]
    return (f"Receipt: `{name}` ran on {host} at {r['at']}, exit {r['exit_code']}, in {r['duration_ms']} ms. "
            f"Gate record {r['seq']}, checked in the chain kept on this computer."
            + (f" Drafted by {' '.join(drafter.values())}, as the app said."
               if drafter and r["request_sha256"] == hashlib.sha256(signed).hexdigest() else ""))


def checked(values):
    """custody(), but a record that cannot be read never blocks a change: (records or None, note or None)."""
    try:
        _, records, warning = custody(values)
        return records, warning
    except (Failed, Broken) as problem:
        return None, f"The gate's record could not be checked: {problem}."


def plain(text):
    return "".join(c if c.isprintable() else "?" for c in text)


def app_label(value):
    """{"name", "version"} as an app gives them, or None when they are not two short plain labels."""
    label = {"name": "", "version": "not-recorded", **(value if isinstance(value, dict) else {})}
    if len(label) == 2 and all(isinstance(text, str) and LABEL.fullmatch(text) and not TOKEN.search(text)
                               for text in label.values()):
        return label
    return None


def request_fields(file):
    """The fields of a request file, {name: text}, a document's exact bytes as text, and who drafted it.

    The file is one JSON object. A string value is the field's value. A value
    {"document": "<path>"} is that file's exact bytes, as the command reads them.
    "drafted_by" is no field: {"name", "version"} of the client that wrote the file.
    """
    try:
        with open(file, "rb") as handle:
            data = handle.read(REQUEST_MAX + 1)
        fields = json.loads(data)
    except (OSError, ValueError):
        raise Failed("the request file is not one readable JSON object") from None
    drafter = fields.pop("drafted_by", None) if isinstance(fields, dict) else None
    if drafter is not None:
        drafter = app_label(drafter)
        if drafter is None:
            raise Failed("drafted_by in the request file is not one short plain name and version")
    if len(data) > REQUEST_MAX or not isinstance(fields, dict) or not 1 <= len(fields) <= 16:
        raise Failed("the request file is not one JSON object of 1 to 16 fields")
    out, documents = {}, {}
    for name, value in fields.items():
        if not FIELD.fullmatch(name):
            raise Failed("a request field name is lowercase letters, digits and underscores")
        if isinstance(value, dict) and list(value) == ["document"] and isinstance(value["document"], str):
            try:
                with open(Path(file).parent / value["document"], "rb") as handle:
                    raw = handle.read(REQUEST_MAX + 1)
                text = raw.decode("utf-8")
            except (OSError, UnicodeDecodeError):
                raise Failed(f"the document for {name} is not a readable UTF-8 file") from None
            if len(raw) > REQUEST_MAX:
                raise Failed(f"the document for {name} is too large")
            out[name], documents[name] = text, "the file " + value["document"]
        elif isinstance(value, str) and len(value) <= 128:
            out[name] = value
        else:
            raise Failed(f"the request field {name} is not a short text or a document")
    return out, documents, drafter


def describe(name, host, fields, documents):
    """The request in plain words, for the person to read before the yes."""
    lines = [f"The request asks `{name}` on {host} with:"]
    for field, value in fields.items():
        if field in documents:
            digest = hashlib.sha256(value.encode()).hexdigest()
            lines.append(f"  {field}: {plain(documents[field])} ({len(value.encode())} bytes, "
                         f"sha256 {digest[:12]})")
        else:
            lines.append(f"  {field}: {plain(value)}")
    return "\n".join(lines)


def canonical(value):
    """Go's json.Marshal bytes for a map: sorted keys, compact, <, > and & escaped."""
    text = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    for raw, escaped in (("<", "\\u003c"), (">", "\\u003e"), ("&", "\\u0026"), (" ", "\\u2028"),
                         (" ", "\\u2029")):
        text = text.replace(raw, escaped)
    return text.encode("utf-8")


def server_id(values=None):
    """The gate host key's SHA256 fingerprint: the server a request names."""
    raw = read_private(KNOWN_HOSTS + (values or gate_values())["at"])
    words = raw.decode("ascii", errors="replace").split() if raw else []
    if len(words) != 3 or words[0] != HOST_ALIAS or words[1] != "ssh-ed25519":
        raise Failed("no gate host key on this computer; run setup again with the install's gate line")
    digest = hashlib.sha256(base64.b64decode(words[2])).digest()
    return "SHA256:" + base64.b64encode(digest).decode().rstrip("=")


def request_line(name, fields, server, now=None, drafter=None):
    now = now or datetime.now(timezone.utc)
    expires = (now + timedelta(minutes=REQUEST_MINUTES)).strftime("%Y-%m-%dT%H:%M:%SZ")
    request = {"version": REQUEST_VERSION, "name": name, "server": server, "nonce": secrets.token_hex(16),
               "expires_at": expires, "fields": fields}
    if drafter:
        request.update({"version": REQUEST_VERSION_V2, "drafted_by": drafter})
    return canonical(request)


class NotSent(Failed):
    """The change ended before the gate could accept it."""


def sign(line, child={}):
    """The approval key's signature over the request line. Never through ssh-agent."""
    child = dict(child)
    environment = {k: v for k, v in child.pop("env", os.environ).items() if k not in ("SSH_AUTH_SOCK", "SSH_AGENT_PID")}
    try:
        result = subprocess.run([KEYGEN, "-Y", "sign", "-f", str(home() / APPROVAL_KEY), "-n", REQUEST_NAMESPACE],
                                input=line, stdout=subprocess.PIPE, env=environment, timeout=60 * REQUEST_MINUTES if child else None, **child)
    except OSError:
        raise NotSent("cannot start ssh-keygen") from None
    except subprocess.TimeoutExpired:
        raise NotSent("your key did not answer in time. Nothing was sent.") from None
    if result.returncode != 0 or not result.stdout.startswith(b"-----BEGIN SSH SIGNATURE-----\n"):
        raise NotSent("the request was not signed (no passphrase, PIN or touch). Nothing was sent.")
    return result.stdout


def export_upload(site, directory, expected=None, **how):
    """Pin both open files before the person approves exactly this export.

    expected holds the digests of the export that the care steps started with."""
    if not re.fullmatch(r"[a-z0-9]([a-z0-9-]{0,38}[a-z0-9])?", site):
        raise Failed("invalid export site")
    fields = {"site": site}
    sources = []
    try:
        with ExitStack() as stack:
            folder = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
            stack.callback(os.close, folder)
            info = os.fstat(folder)
            if info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) != 0o700:
                raise Failed("use a private export directory you own (mode 700)")
            for name, prefix in (("dump.sql", "dump"), ("files.tar", "files")):
                fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=folder)
                source = stack.enter_context(os.fdopen(fd, "rb"))
                info = os.fstat(fd)
                if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid() or info.st_nlink != 1
                        or info.st_mode & 0o022 or not 0 < info.st_size <= 64 << 30):
                    raise Failed("use two protected regular files between 1 byte and 64 GiB each")
                digest = hashlib.sha256()
                remaining = info.st_size
                while remaining:
                    chunk = source.read(min(remaining, 1 << 20))
                    if not chunk:
                        raise Failed("an export file changed before approval")
                    remaining -= len(chunk)
                    digest.update(chunk)
                source.seek(0)
                sources.append((source, info.st_size))
                fields[prefix + "_sha256"] = digest.hexdigest()
                fields[prefix + "_bytes"] = str(info.st_size)
            if expected is not None and any(fields[name] != digest for name, digest in expected.items()):
                raise Failed("the export files changed since this site was started; use another site name for them")
            return run("export-upload", upload=(fields, sources), **how)
    except OSError:
        raise Failed("could not open or read the private export files") from None


def send_export(argv, header, sources, child={}):
    # ssh consumes a pipe while subprocess.run drains both of its output pipes.
    # A refusal closes the read end; it cannot strand a blocked writer.
    read_fd, write_fd = os.pipe()

    def send():
        try:
            with os.fdopen(write_fd, "wb") as body:
                body.write(len(header).to_bytes(4, "big"))
                body.write(header)
                for source, remaining in sources:
                    while remaining:
                        chunk = source.read(min(remaining, 1 << 20))
                        if not chunk:
                            return  # The receiver rejects the short stream.
                        body.write(chunk)
                        remaining -= len(chunk)
        except OSError:
            return  # A closed pipe or short input cannot publish a partial export.

    writer = threading.Thread(target=send)
    writer.start()
    try:
        with os.fdopen(read_fd, "rb") as body:
            return subprocess.run(argv, stdin=body, stdout=subprocess.PIPE, stderr=subprocess.PIPE, **child)
    finally:
        writer.join()


def redeploy(app, now, new, at=None):
    """Ask for one app's new image, in words that the person can check before the yes."""
    name, _, service = app.partition("/")
    if not name or not app.isprintable() or len(app) > 192 or not IMAGE.fullmatch(now) \
            or not IMAGE.fullmatch(new) or not re.search(r"@sha256:[0-9a-f]{64}$", new):
        raise Failed("give the app, the image that it runs now, and the new image with its @sha256: digest")
    body = json.dumps({"version": "dokploy-redeploy-request-v1", "service": name, "compose_service": service,
                       "expected_image": now, "new_image": new}, separators=(",", ":"))
    return run(REDEPLOY, prepared=({"request": body}, {"request": f"redeploy {app}, from {now} to {new}"}), at=at)


def never_accepted(stderr, values, name, before, after):
    """True only when ssh itself says that the key was refused, and the checked record has no row for this change."""
    denied = f"{values['user']}@{values['host']}: Permission denied (".encode()
    if not stderr.rstrip(b"\n").split(b"\n")[-1].startswith(denied):
        return False
    records, note = after
    return before is not None and records is not None and note is None and not any(
        r["name"] == name for r in records[len(before):])


def run(name, request=None, upload=None, prepared=None, *, yes=None, say=None, child={}, strict=False, drafter=None,
        at=None, into=None):
    """Ask, sign, send and show the receipt. prepared is (fields, {field: what its document is}).
    drafter is the app_label of the app that asked, or {} when it gave none.

    The person's own terminal asks, shows and takes the key's PIN, unless the chat's
    form does (changes.py): yes, say and child (for ssh-keygen and ssh) then stand in for it.
    With strict, a gate record that does not check ends it before the yes. at is the address of the
    server whose gate it goes to (gate_values). into is an open file that takes the command's
    output, which is then never shown; its own last words are."""
    yes = yes or ask
    say = say or (lambda text: print(text, flush=True))
    if not NAME.fullmatch(name):
        raise Failed("a named command is lowercase letters, digits and hyphens")
    values = gate_values(at)
    host = values["host"]
    fields = None
    if name == REDEPLOY and prepared is None:  # a request file would not show the images before the yes
        raise Failed("use siteworthy-gate redeploy <app> <image now> <new image>")
    if name == "export-upload" and upload is None:
        raise Failed("use siteworthy-gate export-upload <site> <private export directory>")
    if upload is not None:
        fields, sources = upload
        documents = {}
        server = server_id(values)
    elif prepared is not None:
        fields, documents = prepared
        server = server_id(values)
    elif request is not None:
        fields, documents, drafter = request_fields(request)
        server = server_id(values)
    before, note = checked(values)
    if note:
        say(note)
        if strict:
            raise NotSent(note)
    if fields is not None:
        say(describe(name, host, fields, documents))
        if request is not None or drafter is not None:
            say("  Drafted by: " + (f"{' '.join(drafter.values())} (what the app says about itself; not checked)"
                                    if drafter else "not recorded"))
    if not yes(name, host):
        say("Cancelled. Nothing was sent.")
        return 3
    body, signed = None, b""
    if fields is not None:
        say("Signing the request with your approval key: enter its passphrase, or its PIN and a touch, "
            "only at the prompt that asks for it.")
        signed = request_line(name, fields, server, drafter=drafter)
        body = signed + b"\n" + sign(signed, child)
    say("Touch your security key when it flashes. Enter its PIN or passphrase only at the prompt that asks "
        "for it.")
    try:
        argv = ssh_argv(values, APPROVAL_KEY, name, False, body is not None)
        if upload is not None:
            result = send_export(argv, body, sources, child)
        else:
            result = subprocess.run(argv, input=body,
                                    stdin=subprocess.DEVNULL if body is None else None,
                                    stdout=into or subprocess.PIPE, stderr=subprocess.PIPE, **child)
    except OSError:
        raise Failed("cannot start ssh") from None
    if result.returncode == 255:
        # ssh gives 255 for a refused key, and also for a connection that dropped after the change started.
        if never_accepted(result.stderr, values, name, before, checked(values)):
            raise NotSent("the gate did not accept the approval (no touch or PIN, or a revoked key). Nothing ran.")
        say(f"The connection to the gate ended without an answer for `{name}`. It may have run, or still run: "
            "do not repeat it. Run `siteworthy-gate chain` and read the record.")
        return 4
    answer = gate_answer(result.stderr, name)
    output = (result.stdout or b"")[:65536].decode("utf-8", errors="replace")
    if result.returncode != 0 or into:
        # The command's own reason. The gate's lines are read below.
        output += "\n" + "\n".join(line for line in result.stderr[-65536:].decode("utf-8", errors="replace").splitlines()
                                  if not line.startswith("siteworthy: operator-gate: "))
    for line in filter(None, output.splitlines()):
        say("  | " + plain(line))
    if answer is None:
        say(f"The gate's answer for `{name}` was not understood (exit {result.returncode}). It may have run: "
              "do not repeat it. Run `siteworthy-gate chain` and read the record.")
        return 4
    records, note = checked(values)
    if note:
        say(note)
    if answer[0] == "refused":
        say(f"Refused by the gate: {answer[1]}. Nothing ran.")
        return 3
    proof = receipt(records, name, answer[2], host, signed, drafter) if records and not note else None
    if proof is None:
        say(f"`{name}` ran (exit {answer[1]}, gate record {answer[2]}, from the gate's own line), but that record "
              "is not checked in the chain kept here. Do not repeat it. Ask in the members' channel.")
        return 4
    say(proof)
    return 0 if answer[1] == 0 else 3


def sibling(name):
    spec = importlib.util.spec_from_file_location("siteworthy_" + name, Path(__file__).with_name(name + ".py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def touch_id(words):
    """Keep where 1Password has the approval key's passphrase. Never the passphrase itself."""
    if words == ["off"]:
        directory = summary.config_directory()
        try:
            with suppress(FileNotFoundError):
                os.unlink(TOUCH_FILE, dir_fd=directory)
        finally:
            os.close(directory)
        print("removed. From now on a window asks for your key's passphrase.")
        return 0
    touch = sibling("touch_id")
    if not 1 <= len(words) <= 2 or not touch.REFERENCE.fullmatch(words[0]) or words[1:] and not touch.ACCOUNT.fullmatch(words[1]):
        raise Failed("give the passphrase's secret reference from 1Password, op://<vault>/<item>/<field>, and the account "
                     "when you have more than one")
    if touch.program() is None:
        raise Failed("1Password's command-line tool is not on this computer. Install it, and turn on its integration in "
                     "1Password under Settings > Developer")
    write_private(TOUCH_FILE, "\n".join(words).encode() + b"\n")
    print("saved. From now on 1Password asks for your Touch ID when you approve a change from a window.")
    return 0


def first_site():
    """The guided steps (first_site.py), loaded only when asked for."""
    return sibling("first_site")


def main(argv):
    try:
        host = None
        if argv[:1] == ["--server"] and len(argv) > 2:
            host, argv = argv[1], argv[2:]
            if argv[0] not in ("run", "chain", "export-upload", "redeploy"):
                raise Failed("--server goes with run, chain, export-upload and redeploy")
        if argv[:1] == ["setup"]:
            return setup(argv[1:])
        if len(argv) == 3 and argv[0] == "export-upload":
            return export_upload(argv[1], argv[2], at=host)
        if len(argv) == 4 and argv[0] == "redeploy":
            return redeploy(*argv[1:], at=host)
        if argv[:1] == ["care"]:
            return first_site().main(SimpleNamespace(**globals()), argv[1:])
        if argv == ["chain"]:
            return chain(host)
        if len(argv) == 2 and argv[0] == "approve":
            actions = sibling("actions")
            try:
                return actions.approve(argv[1])
            except (actions.gate.Failed, actions.gate.Broken, actions.gate.summary.Refused) as problem:
                raise Failed(actions.changes.explain(problem)) from None
        if argv[:1] == ["touch-id"]:
            return touch_id(argv[1:])
        if len(argv) == 4 and argv[0] == "run" and argv[2] == "--request":
            return run(argv[1], argv[3], at=host)
        if len(argv) == 2 and argv[0] == "run":
            return run(argv[1], at=host)
        print("usage: siteworthy-gate setup gate <address> <port> ssh-ed25519 <key> <account> | "
              "[--server <address>] chain | [--server <address>] run <name> [--request <file>] | export-upload <site> <private export directory> | "
              "[--server <address>] redeploy <app>[/<service>] <image now> <new image> | "
              "care <site> [--help] | approve <plan> | touch-id <op://vault/item/field> [account] | touch-id off", file=sys.stderr)
        return 2
    except Failed as failure:
        print("siteworthy-gate: " + str(failure), file=sys.stderr)
        return 1
    except Broken as broken:
        print("siteworthy-gate: the gate's record is not a valid chain (" + str(broken) + "). " +
              "Do not trust changes made through it. Ask in the members' channel.", file=sys.stderr)
        return 3
    except summary.Refused as refusal:
        print("siteworthy-gate: " + str(refusal), file=sys.stderr)
        return 2
    except OSError:
        print("siteworthy-gate: " + summary.UNSAFE, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
