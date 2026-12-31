"""Local files for connect.sh and the launcher's named reader check.

No server calls. A named invitation carries a slug and a local binding to its
settings, host pin and public key. Only the original invitation can be rerun.
"""
import base64
import contextlib
import fcntl
import hashlib
import ipaddress
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile


NAME = re.compile(r"[a-z0-9][a-z0-9-]{0,62}")
ADDRESS = re.compile(r"[A-Za-z0-9][A-Za-z0-9.-]*")
KEY = re.compile(rb"ssh-ed25519 [A-Za-z0-9+/]{68}")
ED25519 = b"\x00\x00\x00\x0bssh-ed25519\x00\x00\x00\x20"
HOST = "siteworthy-agency-reader"
# The account a member connects to: a Club install, or the reader on an existing server.
CLUB_ACCOUNTS = ("siteworthy-club-reader", "siteworthy-reader-only")
COLLISION = "the reader's files differ or are incomplete. Leave them in place and ask for a distinct server name"
BAD_WAIT = "~/.config/siteworthy/waiting is not a file this script wrote; move it away first"


class Refused(Exception):
    pass


def require(ok, reason=COLLISION):
    if not ok:
        raise Refused(reason)


def present(path):
    try:
        path.lstat()
    except FileNotFoundError:
        return False
    return True


def private(info, modes=(0o600,)):
    require(stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid() and info.st_nlink == 1
            and stat.S_IMODE(info.st_mode) in modes)


def read(path, limit=16384, modes=(0o600,)):
    private(path.lstat(), modes)
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as f:
        private(os.fstat(f.fileno()), modes)
        data = f.read(limit + 1)
    require(len(data) <= limit)
    return data


def club_address(value):
    # Match the installer’s public IPv4 filter (scripts/club/install_server.py).
    try:
        address = ipaddress.IPv4Address(value)
    except ValueError:
        return False
    excluded = ("0.0.0.0/8", "10.0.0.0/8", "100.64.0.0/10", "127.0.0.0/8", "169.254.0.0/16",
                "172.16.0.0/12", "192.168.0.0/16", "224.0.0.0/4", "240.0.0.0/4")
    return str(address) == value and not any(address in ipaddress.IPv4Network(net) for net in excluded)


def anonymous_line(data):
    # A run-card pair can carry a user@host comment on either half. Compare
    # only the algorithm and key. Do not forward a comment or a second line.
    line = re.fullmatch(rb"(" + KEY.pattern + rb")(?: [^\x00-\x1f\x7f]*)?\n", data)
    require(line and base64.b64decode(line[1].split()[1], validate=True).startswith(ED25519))
    return line[1]


def public_key(key, anonymous=False):
    private(key.lstat())
    result = subprocess.run(["ssh-keygen", "-y", "-P", "", "-f", str(key)], stdin=subprocess.DEVNULL,
                            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=5)
    if anonymous:
        require(result.returncode == 0, "the reader key must be ed25519 without a passphrase")
        public = anonymous_line(result.stdout)
        require(anonymous_line(read(Path(str(key) + ".pub"), modes=(0o600, 0o644))) == public)
        return public
    public = result.stdout.strip()
    require(result.returncode == 0 and KEY.fullmatch(public), "the reader key must be ed25519 without a passphrase")
    require(read(Path(str(key) + ".pub")) in (public + b"\n", public + b" \n"))
    return public


def matches(path, profile):
    # Members may add a local voice preference. Leave it byte for byte
    # and still compare every line that decides where this reader goes.
    lines = read(path).splitlines(keepends=True)
    voice = [line for line in lines if re.fullmatch(rb"voice=(?:terse|standard|detailed)\n?", line)]
    if len(voice) == 1:
        lines.remove(voice[0])
    return b"".join(lines) == profile


def publish(path, source, undo):
    # link is an atomic create, even when another writer arrived after preflight.
    info = source.lstat()
    os.link(source, path)
    undo.callback(remove_if_ours, path, info)


def remove_if_ours(path, info):
    if present(path) and os.path.samestat(info, path.lstat()):
        path.unlink()


def write(path, data, undo=None, previous=None):
    if data == previous:
        return
    with tempfile.TemporaryDirectory(dir=path.parent) as directory:
        source = Path(directory) / "file"
        source.write_bytes(data)
        if previous is None:
            if undo is None:
                os.link(source, path)
            else:
                publish(path, source, undo)
        else:
            require(read(path, len(previous), (0o600, 0o644)) == previous)
            os.replace(source, path)


class Reader:
    def __init__(self, server):
        require(not server or NAME.fullmatch(server))
        home = os.environ["HOME"]
        # OpenSSH expands tokens, variables and Include patterns even in quotes.
        require(home.startswith("/") and not re.search(r'[\x00-\x1f\x7f"%$\\*?\[\]]', home),
                "HOME cannot be used safely in SSH settings")
        self.server = server
        self.home = Path(home)
        self.ssh = self.home / ".ssh"
        self.config = self.home / ".config/siteworthy"
        self.connections = self.config / "connections"
        self.waiting = self.config / "waiting"
        suffix = "-" + server if server else ""
        self.host = server + ".siteworthy-invite.invalid" if server else HOST
        self.settings = self.config / ("ssh-agency-reader" + suffix + ".conf")
        self.known = self.config / ("known_hosts-agency-reader" + suffix)
        self.key = self.ssh / ("siteworthy_agency_reader" + ("_" + server if server else "") + "_ed25519")
        self.pub = Path(str(self.key) + ".pub")
        self.pending = Path(str(self.key) + ".pending")

    def directories(self, installing=False):
        for path in (self.ssh, self.config.parent, self.config, self.connections):
            if installing and not present(path):
                continue
            info = path.lstat()
            require(stat.S_ISDIR(info.st_mode) and info.st_uid == os.getuid() and not info.st_mode & 0o022)
            if path in (self.config, self.connections):
                require(stat.S_IMODE(info.st_mode) == 0o700)

    def render(self, address, port, host_key):
        require(ADDRESS.fullmatch(address) and re.fullmatch("[1-9][0-9]{0,4}", port) and int(port) <= 65535
                and KEY.fullmatch(host_key))
        if self.server:
            require(base64.b64decode(host_key.split()[1], validate=True).startswith(ED25519),
                    "the server needs an ed25519 host key")
        known = self.host.encode() + b" " + host_key + b"\n"
        header = ("# Written by connect.sh from the invite. Do not edit." if self.server else
                  "# Written by connect.sh from the invite. Run it again to change this file.")
        settings = f"""{header}
Host {self.host}
    HostName {address}
    Port {port}
    HostKeyAlias {self.host}
    UserKnownHostsFile "{self.known}"
    GlobalKnownHostsFile /dev/null
    StrictHostKeyChecking yes
    IdentityFile "{self.key}"
    IdentitiesOnly yes
    IdentityAgent none
""".encode()
        return {self.known: known, self.settings: settings}

    def profile(self, name, account, files, public):
        require(NAME.fullmatch(name) and re.fullmatch("[a-z0-9][a-z0-9_-]{0,31}", account))
        body = f"host={self.host}\nuser={account}\nstate_dir=/var/lib/siteworthy\n".encode()
        if self.server:
            require(name == self.server or name.startswith(self.server + "-"))
            data = b"\0".join((name.encode(), body, files[self.settings], files[self.known], public))
            body += f"invite={self.server}:{hashlib.sha256(data).hexdigest()}\n".encode()
        return body

    def waiting_names(self):
        if not present(self.waiting):
            return []
        try:
            data = read(self.waiting, 4096)
            names = data.decode("ascii").split("\n")
            require(names.pop() == "" and names and len(names) == len(set(names))
                    and all(NAME.fullmatch(n) for n in names))
        except (OSError, UnicodeError, Refused):
            raise Refused(BAD_WAIT) from None
        return names

    def merge_waiting(self, names, failed, preflight=False):
        old = self.waiting_names()
        require(set(failed) <= set(names) and all(NAME.fullmatch(n) for n in names))
        new = [name for name in old if name not in names] + list(failed)
        data = "".join(name + "\n" for name in new).encode()
        require(len(data) <= 4096, "too many waiting connections")
        if preflight or set(old) == set(new):
            return
        if not new:
            self.waiting.unlink()
        else:
            previous = "".join(name + "\n" for name in old).encode() if old else None
            write(self.waiting, data, previous=previous)

    def reader_state(self):
        """True when any reader's connection, selection, settings or host pin is saved here."""
        return present(self.config) and any(
            name in ("connection", "connections", "current", "waiting")
            or name.startswith(("ssh-agency-reader", "known_hosts-agency-reader"))
            for name in os.listdir(self.config))

    def preflight(self, names):
        # Do this before offering a public key and again before installing.
        # Never turn a dangling selection into a working connection by
        # creating its missing profile, or choose over existing profiles.
        self.merge_waiting(names, names, preflight=True)
        current = self.config / "current"
        problem = "the saved selection is missing or unusable. Check your existing connections before adding a reader"
        if not present(current):
            require(not present(self.connections) or not any(
                NAME.fullmatch(p.name) for p in self.connections.iterdir()), problem)
            return True
        # Keep an existing legacy selection untouched. Only check that it
        # names a real local file, without loading another reader's details.
        try:
            name = read(current, 4096, (0o600, 0o644)).decode("ascii")
            if name.endswith("\n"):
                name = name[:-1]
            require(NAME.fullmatch(name))
            private((self.connections / name).lstat(), (0o600, 0o644))
        except (OSError, UnicodeError, Refused):
            raise Refused(problem) from None
        return False

    def new_key(self, undo):
        # Generate off to the side. Neither ssh-keygen nor a later
        # failure can replace a key that was present when we started.
        with tempfile.TemporaryDirectory(dir=self.ssh) as temp:
            key = Path(temp) / "reader"
            subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", "", "-f", str(key)],
                           stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                           timeout=10, check=True)
            public = public_key(key)
            publish(self.key, key, undo)
            publish(self.pub, Path(str(key) + ".pub"), undo)
        return public

    def challenge(self, address, port, member):
        network = ipaddress.IPv4Network("100.64.0.0/10")
        require(self.server and address != member and re.fullmatch(r"[1-9][0-9]{3,4}", port)
                and 1024 <= int(port) <= 65535, "check the name, distinct tailnet addresses and reader port")
        for value in (address, member):
            try:
                parsed = ipaddress.IPv4Address(value)
            except ValueError:
                raise Refused("one tailnet IPv4 address per device is required") from None
            require(parsed in network and str(parsed) == value, "one tailnet IPv4 address per device is required")
        require(not any(present(path) for path in (self.settings, self.known, self.connections / self.server)))
        require(self.server not in self.waiting_names())
        return f"reader-only-v1 {self.server} {address} {port} {member} ".encode()

    @staticmethod
    def record(challenge, public):
        return b"reader-pending-v1 " + hashlib.sha256(challenge + public).hexdigest().encode() + b"\n"

    def prepared_key(self, challenge):
        marker = self.pending.lstat()
        private(marker)
        require(present(self.key) and present(self.pub))
        public = public_key(self.key)
        # Check after key derivation too. A changed marker must survive a
        # rejected finish, even when the other files have just been staged.
        require(read(self.pending, 128) == self.record(challenge, public)
                and os.path.samestat(marker, self.pending.lstat()), "the pending reader or member address differs")
        return public

    def prepare(self, address, port, member):
        self.directories(installing=True)
        require(not present(self.config / "connection"))
        challenge = self.challenge(address, port, member)
        self.preflight([self.server])
        if present(self.pending):
            return self.prepared_key(challenge)
        require(not present(self.key) and not present(self.pub))
        with contextlib.ExitStack() as undo:
            if not present(self.ssh):
                self.ssh.mkdir(0o700)
                undo.callback(self.ssh.rmdir)
            public = self.new_key(undo)
            write(self.pending, self.record(challenge, public), undo)
            undo.pop_all()
        return public

    def setup(self, address, port, host_key, *sites, action="setup", member=""):
        self.directories(installing=True)
        require(not present(self.config / "connection"),
                "this computer has a single connection file; move it to ~/.config/siteworthy/connections/<name> first")
        files = self.render(address, port, host_key.encode())
        # Only --use-club-key and --server-connect save an unnamed reader-only account.
        # --server-connect also saves a named one: a second server, or (login) a server
        # where the reader runs in the person's own account.
        named = bool(self.server) and action in ("club", "login")
        club = any(site.endswith(":siteworthy-club-reader") for site in sites) or action in ("club", "login")
        existing = any(present(path) for path in files)
        if club:
            # The Club installer enrolls this dedicated pair before creating
            # its host key. Never infer permission to reuse a loose pair.
            name, _, account = sites[0].partition(":")
            require((named and name == self.server or not self.server and action in ("club", "setup")) and len(sites) == 1
                    and (account not in (*CLUB_ACCOUNTS, "root") if action == "login" else
                         account in CLUB_ACCOUNTS and int(port) >= 1024 and port != "3000")
                    and club_address(address) and base64.b64decode(host_key.split()[1], validate=True).startswith(ED25519),
                    "use the verified two-line Club invitation")
            require(existing or action != "setup",
                    "verify the enrolled Club key and invitation before first use with --use-club-key")
            require(present(self.key) and present(self.pub), "the pre-created Club reader pair is required")
            # A saved scan, a sign-in or a voice choice may already be here. Another
            # reader may not: its files and this one's cannot share a computer account.
            require(existing or named or not self.reader_state(),
                    "this computer already reads another server. Give the new one a short name: run "
                    "--existing-server-command <short name>, then --server-connect with that name")
            require(not named or not present(self.pending), "this name belongs to a pending reader")
        elif action == "finish":
            require(sites == (self.server + ":siteworthy-reader-only",) and present(self.pending),
                    "there is no matching pending reader. Use the ordinary invite to recheck an established connection")
            require(not existing)
            challenge = self.challenge(address, port, member)
            public = self.prepared_key(challenge)
            require(host_key.encode() != public, "the reader and member must use different keys")
        else:
            require(action == "setup" and (not self.server or not present(self.pending)),
                    "verify the reader invitation with the owner first, then use --finish-reader")
            existing = existing or present(self.key) or present(self.pub)
        if existing:
            require(all(present(path) for path in (*files, self.key, self.pub)))
            require(all(read(path) == data for path, data in files.items()))
        if existing or action in ("club", "login"):
            public = public_key(self.key, anonymous=not self.server)
            require(not club or public != host_key.encode())
        profiles = dict(site.split(":") for site in sites)
        require(profiles and len(profiles) == len(sites))
        missing = {}
        for name, account in profiles.items():
            require(NAME.fullmatch(name) and re.fullmatch("[a-z0-9][a-z0-9_-]{0,31}", account))
            path = self.connections / name
            if present(path):
                require(existing and matches(path, self.profile(name, account, files, public)),
                        f"connection {name} already exists and is not from this invite; nothing written")
            else:
                require(not existing or (not self.server and not club))
                if action != "finish":
                    require(not present(Reader(name).pending), "this connection name belongs to a pending reader")
                missing[path] = account
        # Matching the endpoint alone cannot tell an agency key from a
        # dedicated Club key. An extension must retain a matching profile.
        require(not existing or len(missing) < len(profiles),
                "include an existing site in this invite or use a new server name")
        select = self.preflight(profiles)
        current = self.config / "current"
        shared = self.ssh / "config"
        include = f'Include "{self.settings}"'.encode()
        old = None
        add = not self.server and not club and not shared.is_symlink()
        if add and present(shared):
            old = read(shared, 1 << 20, (0o600, 0o644))
            add = include not in old.splitlines()
        with contextlib.ExitStack() as undo:
            for path in (self.ssh, self.config.parent, self.config, self.connections):
                if not present(path):
                    path.mkdir(0o700)
                    undo.callback(path.rmdir)
            if not existing:
                if action == "setup":
                    public = self.new_key(undo)
                for path, data in files.items():
                    write(path, data, undo)
            for path, account in missing.items():
                write(path, self.profile(path.name, account, files, public), undo)
            if select:
                write(current, (next(iter(profiles)) + "\n").encode(), undo)
            # Only anonymous invites use the shared SSH config. Publish
            # the one replacement last, after every exclusive creation.
            if add:
                write(shared, include + b"\n" + (old or b""), undo, previous=old)
            if action == "finish":
                # Complete only after all exclusive creations. A failed finish
                # leaves the pending pair in place for the same verified invite.
                require(self.prepared_key(challenge) == public)
                self.pending.unlink()
            undo.pop_all()
        # A failed recheck is not a new enrollment. In particular the
        # device address today may differ from the one originally approved.
        reader_only = self.server and profiles == {self.server: "siteworthy-reader-only"}
        if action == "finish" or (existing and reader_only):
            return ""
        return public.decode("ascii")


def verify(values, name):
    """Check the exact template, pinned host and matching key before any SSH launch."""
    reader = Reader(values["invite"].split(":")[0])
    require(reader.server and name and reader.host == values["host"] and values.get("user")
            and values["state_dir"] == "/var/lib/siteworthy"
            and set(values) <= {"host", "user", "state_dir", "invite", "voice"})
    reader.directories()
    require(not present(reader.pending))
    settings = read(reader.settings)
    known = read(reader.known)
    endpoint = re.search(rb"\n    HostName ([A-Za-z0-9.-]+)\n    Port ([0-9]+)\n", settings)
    require(endpoint)
    files = reader.render(endpoint[1].decode(), endpoint[2].decode(), known.partition(b" ")[2].rstrip(b"\n"))
    require(files == {reader.settings: settings, reader.known: known})
    profile = reader.profile(name, values["user"], files, public_key(reader.key))
    require(profile.endswith(("invite=" + values["invite"] + "\n").encode()))


if __name__ == "__main__":
    os.umask(0o077)
    try:
        reader = Reader(sys.argv[2])
        fd = os.open(reader.home, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            if sys.argv[1] == "prepare":
                require(len(sys.argv) == 6)
                print(reader.prepare(*sys.argv[3:]).decode("ascii"))
            elif sys.argv[1] in ("setup", "finish", "club", "login"):
                require(len(sys.argv) >= 8)
                print(reader.setup(*sys.argv[4:], action=sys.argv[1], member=sys.argv[3]))
            else:
                require(sys.argv[1] == "waiting")
                reader.directories()
                reader.merge_waiting(sys.argv[3].split(), sys.argv[4].split())
        finally:
            os.close(fd)
    except Refused as error:
        sys.exit("connect: " + str(error))
    except BlockingIOError:
        sys.exit("connect: another update is in progress. Run this invitation again")
    except (OSError, ValueError, IndexError, KeyError, subprocess.SubprocessError):
        sys.exit("connect: cannot safely read or save this reader's files")
