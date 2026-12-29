"""A Club member's server: the one command to run there, and the connection back.

  siteworthy-mcp --server-command            for a new server: make this computer's reader key once, print the command
  siteworthy-mcp --existing-server-command   the same for a server that already runs sites: the read-only reader
  siteworthy-mcp --server-connect            paste the reader line the server printed, save it, check it

The command carries public key halves only. The reader line is pasted in the
person's own terminal, never in a chat. Connecting uses reader_invite.py, the
same files and rules as connect.sh --use-club-key. No server is contacted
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
TTY = "/dev/tty"
LAUNCHER = _HELPER.parent.parent / "bin/siteworthy-mcp"


def club_server(reader, account="siteworthy-club-reader"):
    """The address and reader port of the Club server this account reads, or None when it reads none."""
    reader.directories(installing=True)
    if not reader.reader_state():
        return None
    names = sorted(reader.connections.iterdir()) if invite.present(reader.connections) else []
    address = re.search(rb"^    HostName ([0-9.]+)\n    Port ([0-9]+)$", invite.read(reader.settings), re.M) \
        if invite.present(reader.settings) else None
    invite.require(len(names) == 1 and f"user={account}\n".encode() in invite.read(names[0]) and address,
                   "this account already reads another server. Use a separate computer account for the new one")
    return address[1].decode(), address[2].decode()


def reader_public(reader, connected):
    """This computer's reader key for the Club server, made on the first run.

    A key that was already here is never enrolled: the record says this command
    made it, or the saved Club connection already uses it.
    """
    made = reader.config / MADE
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
    """True when this account's one saved connection is a read-only reader on an existing server."""
    names = sorted(reader.connections.iterdir()) if invite.present(reader.connections) else []
    return len(names) == 1 and b"user=siteworthy-reader-only\n" in invite.read(names[0])


def server_command(reader):
    if reads_existing(reader):  # every renewal message names --server-command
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
              "For another server, use a separate computer account.\n")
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
          f"sh {shlex.quote(str(LAUNCHER))} --server-connect")
    return 0


def existing_server_command(reader):
    connected = club_server(reader, "siteworthy-reader-only")
    command = f"curl -fsSL {SERVER_SCRIPT} | sudo sh -s -- --reader-only --reader-key '{reader_public(reader, connected)}'"
    if connected:
        command += f" --for-server {connected[0]}"
        print(f"This computer account already reads your server at {connected[0]}. On that server, this command only "
              "gives your key a new end date:\n\n  " + command)
        print("\nYou do not need to paste the reader line again. For another server, use a separate computer account.")
        return 0
    print("On the server that already runs your sites, run this one command:\n\n  " + command)
    print("\nIt holds a public key only. It checks the server before it changes anything. Then it adds the signed "
          "Siteworthy program, one locked account, a read-only connection on port 2222 and an hourly read. It does "
          "not touch your web server, sites, containers or SSH service.")
    print("To look first and change nothing, run:\n\n  "
          f"curl -fsSL {SERVER_SCRIPT} | sudo sh -s -- --reader-only --check\n")
    print("At the end the server prints a line that starts with \"reader\". Back on this computer, run:\n\n  "
          f"sh {shlex.quote(str(LAUNCHER))} --server-connect")
    return 0


def server_connect():
    try:
        with open(TTY, "r+b", buffering=0) as terminal:
            terminal.write(b"Paste the line that starts with \"reader\", then press Enter:\n")
            line = b""
            while not line.endswith(b"\n") and len(line) < 512 and (byte := terminal.read(1)):
                line += byte
    except OSError:
        raise invite.Refused("run this in your own terminal, so the line stays out of chat") from None
    match = READER_LINE.fullmatch(line.decode("ascii", "replace").strip())
    invite.require(match, "that is not the reader line. Copy the whole line that starts with \"reader\"")
    address, port, host_key, name, account = match.groups()

    def helper(*arguments):
        return subprocess.run([sys.executable, "-I", "-B", str(_HELPER), *arguments],
                              stdout=subprocess.DEVNULL).returncode
    if helper("club", "", "", address, port, host_key, f"{name}:{account}") != 0:
        return 2
    connected = subprocess.run(["sh", str(LAUNCHER), "--check", name]).returncode == 0
    if helper("waiting", "", name, "" if connected else name) != 0:
        return 2
    if connected:
        print("Connected. Open a new session and ask Figaro \"What's running here?\"")
        return 0
    print(f"The connection is saved, but the server did not answer. Allow inbound port {port} in your provider's "
          f"firewall, then run this again.")
    return 1


def main(argv):
    os.umask(0o077)
    try:
        if argv == ["--server-connect"]:
            return server_connect()
        command = {"--server-command": server_command, "--existing-server-command": existing_server_command}.get(
            argv[0] if len(argv) == 1 else None)
        invite.require(command, "unsupported arguments")
        reader = invite.Reader("")
        fd = os.open(reader.home, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return command(reader)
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
