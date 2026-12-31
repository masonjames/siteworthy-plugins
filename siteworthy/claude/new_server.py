"""Your own server: the one command to run there, and the connection back.

  siteworthy-mcp --server-command            for a new server: make this computer's reader key once, print the command
  siteworthy-mcp --existing-server-command [name]   the same for a server that already runs sites: the read-only reader
  siteworthy-mcp --no-sudo-server-command <name> [address]   the same reader, where your account on the server has no sudo
  siteworthy-mcp --server-connect [name]     paste the reader line the server printed, save it, check it

One computer can read several servers. Each server after the first has a short
name, which gives it its own key, host pin and settings.

The command carries public key halves only. The reader line is pasted in the
person's own terminal, never in a chat. Connecting uses reader_invite.py, the
same files and rules as connect.sh. No server is contacted
before the final check. See docs/club-install.md.
"""
import contextlib
import fcntl
import importlib.util
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys

sys.dont_write_bytecode = True  # the plugin tree must stay free of __pycache__
_HELPER = Path(__file__).resolve().with_name("reader_invite.py")
_spec = importlib.util.spec_from_file_location("siteworthy_reader_invite", _HELPER)
invite = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(invite)

SERVER_SCRIPT = "https://siteworthy.dev/server.sh"
MADE = "club-reader-key"  # the public half of the key --server-command made
APPROVAL_KEY = ".ssh/siteworthy_club_approval"
APPROVAL_LINE = re.compile(r"(ssh-ed25519|sk-ssh-ed25519@openssh\.com) ([A-Za-z0-9+/=]{68,200})(?: [^\x00-\x1f\x7f]*)?\n?")
READER_LINE = re.compile(r"reader ([0-9.]{7,15}) ([1-9][0-9]{3,4}) (ssh-ed25519 [A-Za-z0-9+/]{68})"
                         r" ; site ([a-z0-9][a-z0-9-]{0,62}) (" + "|".join(invite.CLUB_ACCOUNTS) + ")")
# The reader in the person's own account (server.sh --no-sudo), over the server's own SSH service.
LOGIN_LINE = re.compile(r"reader ([0-9.]{7,15}) ([1-9][0-9]{0,4}) (ssh-ed25519 [A-Za-z0-9+/]{68})"
                        r" ; login ([a-z0-9][a-z0-9-]{0,62}) ([a-z0-9][a-z0-9_-]{0,31})")
ANOTHER = ("For another server that already runs sites, use --existing-server-command <short name>, "
           "or --no-sudo-server-command <short name> without sudo.")
TTY = "/dev/tty"
LAUNCHER = _HELPER.parent.parent / "scripts/siteworthy-mcp"


def own(reader):
    """The one saved connection that belongs to this reader's files, or None."""
    names = sorted(reader.connections.iterdir()) if invite.present(reader.connections) else []
    host = f"host={reader.host}\n".encode()
    saved = [invite.read(path) for path in names if path.is_file() and not path.is_symlink()]
    saved = [body for body in saved if host in body]
    return saved[0] if len(saved) == 1 else None


def club_server(reader, account="siteworthy-club-reader"):
    """The address and port of the server these files read, or None when they read none."""
    reader.directories(installing=True)
    # A named reader has its own files, so only those matter. Without a name, any reader's do.
    if not (invite.present(reader.settings) if reader.server else reader.reader_state()):
        return None
    body = own(reader)
    address = re.search(rb"^    HostName ([0-9.]+)\n    Port ([0-9]+)$", invite.read(reader.settings), re.M) \
        if invite.present(reader.settings) else None
    ours = body and address and (f"user={account}\n".encode() in body if account else True)
    invite.require(ours, f"the name {reader.server} already belongs to another kind of connection. Choose another short name"
                   if reader.server else "this computer already reads another server. Give the new one a short name: "
                   "--existing-server-command <short name>, or --no-sudo-server-command <short name> without sudo")
    return address[1].decode(), address[2].decode()


def marker(reader):
    return reader.config / (MADE + ("-" + reader.server if reader.server else ""))


def reader_public(reader, connected):
    """This computer's reader key for one server, made on the first run.

    A key that was already here is never enrolled: the record says this command
    made it, or the saved Club connection already uses it.
    """
    made = marker(reader)
    if invite.present(reader.key) or invite.present(reader.pub):
        public = invite.public_key(reader.key, anonymous=True)
        invite.require(connected or (invite.present(made) and invite.read(made) == public + b"\n"),
                       f"{reader.key} was here before and this command did not make it. If nothing uses it, move it "
                       "and its .pub file away, then run this again")
        return public.decode()
    invite.require(not connected, f"the key for your server is missing: {reader.key}")
    with contextlib.ExitStack() as undo:
        for folder in (reader.ssh, reader.config.parent, reader.config):
            if not invite.present(folder):
                folder.mkdir(0o700)
                undo.callback(folder.rmdir)
        public = reader.new_key(undo)
        invite.write(made, public + b"\n", undo, invite.read(made) if invite.present(made) else None)
        undo.pop_all()
    return public.decode()


def approval_public(home):
    path = home / (APPROVAL_KEY + ".pub")
    if not invite.present(path):
        return None
    line = APPROVAL_LINE.fullmatch(invite.read(path, 1024, (0o600, 0o644)).decode("ascii", "replace"))
    invite.require(line, f"~/{APPROVAL_KEY}.pub is not one ed25519 public key")
    return f"{line[1]} {line[2]}"


def gate_port(reader):
    """The operator gate's port when siteworthy-gate saved another than the default, or None."""
    path = reader.config / "gate"
    line = re.search(rb"^port=([1-9][0-9]{0,4})$", invite.read(path), re.M) if invite.present(path) else None
    return line[1].decode() if line and line[1] != b"2223" else None


def reads_existing(reader):
    """True when these files read a server through its read-only reader (server.sh --reader-only)."""
    return b"user=siteworthy-reader-only\n" in (own(reader) or b"")


def selected():
    """The reader of the selected connection when these commands made its key under a name, or None."""
    current = invite.Reader("").config / "current"
    name = invite.read(current, 64, (0o600, 0o644)).decode("ascii", "replace").strip() if invite.present(current) else ""
    reader = invite.Reader(name) if invite.NAME.fullmatch(name) else None
    return reader if reader and invite.present(marker(reader)) and own(reader) else None


def server_command(reader):
    # Every renewal message names --server-command, whatever the selected connection is.
    if named := selected():
        code = (existing_server_command if reads_existing(named) else no_sudo_server_command)(named)
        if not own(reader):
            return code
        print("\nThis computer reads another server too, with its own key:\n")
    if reads_existing(reader):
        return existing_server_command(reader)
    approval = approval_public(reader.home)
    connected = club_server(reader)
    command = f"curl -fsSL {SERVER_SCRIPT} | sudo sh -s -- --reader-key '{reader_public(reader, connected)}'"
    if connected:
        address, port = connected
        command += f" --for-server {address}"
        # A run without them would move the reader or the gate back to the default port.
        if port != "2222":
            command += f" --reader-port {port}"
        if gate := gate_port(reader):
            command += f" --gate-port {gate}"
    if approval:
        command += f" --approval-key '{approval}'"
    if connected:
        print(f"This computer account already reads your server at {address}. This command works only there. "
              f"{ANOTHER}\n")
    print(("On that server" if connected else "On your new Ubuntu 24.04 server") + ", run this one command:\n\n  "
          + command)
    print("\nIt holds public keys only. It checks the server before it changes anything.")
    if not approval:
        print("This first install is read-only. To approve changes later, make an approval key (Figaro shows how) "
              "and run this again.")
    if connected:
        print("It also renews this computer's reader key: the new end date is in its closing text. You do not need to "
              "paste the reader line again. When it is done, ask Figaro to check the connection.")
        return 0
    print("At the end the server prints a line that starts with \"reader\". Back on this computer, run:\n\n  "
          + connect_command(reader))
    return 0


def connect_command(reader):
    return f"sh {shlex.quote(str(LAUNCHER))} --server-connect" + (" " + reader.server if reader.server else "")


def existing_server_command(reader):
    connected = club_server(reader, "siteworthy-reader-only")
    command = f"curl -fsSL {SERVER_SCRIPT} | sudo sh -s -- --reader-only --reader-key '{reader_public(reader, connected)}'"
    if connected:
        command += f" --for-server {connected[0]}"
        print(f"This computer account already reads your server at {connected[0]}. On that server, this command only "
              "gives your key a new end date:\n\n  " + command)
        print("\nYou do not need to paste the reader line again. " + ANOTHER)
        return 0
    print("On the server that already runs your sites, run this one command:\n\n  " + command)
    print("\nIt holds a public key only. It checks the server before it changes anything. Then it adds the signed "
          "Siteworthy program, one locked account, a read-only connection on port 2222 and an hourly read. It does "
          "not touch your web server, sites, containers or SSH service.")
    print("To look first and change nothing, run:\n\n  "
          f"curl -fsSL {SERVER_SCRIPT} | sudo sh -s -- --reader-only --check\n")
    print("At the end the server prints a line that starts with \"reader\". Back on this computer, run:\n\n  "
          + connect_command(reader))
    return 0


def no_sudo_server_command(reader, address=""):
    connected = club_server(reader, None)
    invite.require(not connected or not reads_existing(reader), f"the name {reader.server} belongs to a server where the "
                   "reader was added with sudo. Use --existing-server-command, or choose another short name")
    command = f"curl -fsSL {SERVER_SCRIPT} | sh -s -- --no-sudo --reader-key '{reader_public(reader, connected)}'"
    address = connected[0] if connected else address
    known = f" --address {address}" if address else ""  # a server behind NAT cannot tell its public address
    command += known
    if connected:
        print(f"This computer already reads {reader.server} at {connected[0]}. To give its key a new end date, log in to "
              "that server with the same account and run these two commands. The first removes the reader:\n\n  "
              f"curl -fsSL {SERVER_SCRIPT} | sh -s -- --no-sudo --uninstall\n\n  {command}")
        print("\nYou do not need to paste the reader line again.")
        return 0
    print("Log in to the server over SSH with your own account, then run this one command:\n\n  " + command)
    print("\nIt needs no sudo and holds a public key only. It checks the account before it changes anything. Then it puts "
          "the signed Siteworthy program in that account's own folder and adds one line to its SSH key file. "
          "That key can only read, and it ends after 90 days. Without sudo the reader cannot see Docker or other "
          "accounts' private files.")
    print("To look first and change nothing, run:\n\n  "
          f"curl -fsSL {SERVER_SCRIPT} | sh -s -- --no-sudo --check{known}\n")
    print("At the end the server prints a line that starts with \"reader\". Back on this computer, run:\n\n  "
          + connect_command(reader))
    return 0


def server_connect(server=""):
    try:
        with open(TTY, "r+b", buffering=0) as terminal:
            terminal.write(b"Paste the line that starts with \"reader\", then press Enter:\n")
            line = b""
            while not line.endswith(b"\n") and len(line) < 512 and (byte := terminal.read(1)):
                line += byte
    except OSError:
        raise invite.Refused("run this in your own terminal, so the line stays out of chat") from None
    text = line.decode("ascii", "replace").strip()
    match = READER_LINE.fullmatch(text) or LOGIN_LINE.fullmatch(text)
    invite.require(match, "that is not the reader line. Copy the whole line that starts with \"reader\"")
    address, port, host_key, name, account = match.groups()
    own_account = match.re is LOGIN_LINE
    invite.require(server or not own_account, "this line is for a server without sudo. Run --server-connect with the "
                   "short name you gave it")
    name = server or name

    def helper(*arguments):
        return subprocess.run([sys.executable, "-I", "-B", str(_HELPER), *arguments],
                              stdout=subprocess.DEVNULL).returncode
    if helper("login" if own_account else "club", server, "", address, port, host_key, f"{name}:{account}") != 0:
        return 2
    connected = subprocess.run(["sh", str(LAUNCHER), "--check", name]).returncode == 0
    if helper("waiting", server, name, "" if connected else name) != 0:
        return 2
    if connected:
        print("Connected. Open a new session and ask Figaro \"What's running here?\"")
        if server:
            print(f"To read this server in the next session, run:\n\n  sh {shlex.quote(str(LAUNCHER))} --use {name}")
        return 0
    if own_account:
        print("The connection is saved, but the server did not accept it. Check that you ran the command on this server "
              "with the same account. If it still fails, ask your provider if this account may use its own SSH key and "
              "has shell access: some accounts can only transfer files.")
        return 1
    print(f"The connection is saved, but the server did not answer. Allow inbound port {port} in your provider's "
          f"firewall, then run this again.")
    return 1


def main(argv):
    os.umask(0o077)
    try:
        verb, name = argv[0] if argv else "", argv[1] if len(argv) > 1 else ""
        commands = {"--server-command": server_command, "--existing-server-command": existing_server_command,
                    "--no-sudo-server-command": no_sudo_server_command}
        address = argv[2] if len(argv) == 3 and verb == "--no-sudo-server-command" else ""
        invite.require(len(argv) in (1, 2, 3 if address else 2) and (verb in commands or verb == "--server-connect")
                       and not (verb == "--server-command" and name), "unsupported arguments")
        invite.require(name or (verb != "--no-sudo-server-command" and len(argv) == 1),
                       "give this server a short name, for example: --no-sudo-server-command cloud")
        invite.require(not name or invite.NAME.fullmatch(name),
                       "a short name has only small letters, digits and hyphens")
        invite.require(not address or invite.club_address(address), "that is not a public IPv4 address")
        if verb == "--server-connect":
            return server_connect(name)
        command, reader = commands[verb], invite.Reader(name)
        fd = os.open(reader.home, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return command(reader, address) if address else command(reader)
        finally:
            os.close(fd)
    except invite.Refused as error:
        print("siteworthy: " + str(error), file=sys.stderr)
    except BlockingIOError:
        print("siteworthy: another setup is running. Try again", file=sys.stderr)
    except (OSError, ValueError, KeyError, subprocess.SubprocessError):
        print("siteworthy: cannot safely read or save this computer's reader key", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
