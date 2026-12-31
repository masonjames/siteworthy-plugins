"""The approval key's passphrase, from 1Password, after a Touch ID. An SSH_ASKPASS program.

The key's file stays encrypted, and its passphrase is only in 1Password. 1Password's
command `op` asks for Touch ID once per terminal session, for 10 minutes. So each
approval gets a new terminal of its own, which ends with it: 1Password asks every time,
and no other program can use this session. `op` writes to ssh directly. The passphrase
passes through no Siteworthy process.
"""
import fcntl
import os
import pty
import re
import signal
import subprocess
import sys
import termios

SECONDS = 120
PROGRAMS = ("/opt/homebrew/bin/op", "/usr/local/bin/op", "/usr/bin/op")
REFERENCE = re.compile(r"op://[^/\s\x00-\x1f][^/\x00-\x1f]*(/[^/\x00-\x1f]+){2,3}")
ACCOUNT = re.compile(r"[A-Za-z0-9][A-Za-z0-9.@_-]{0,127}")
# A token of another kind would answer without the person.
OTHER_SIGN_INS = ("OP_SERVICE_ACCOUNT_TOKEN", "OP_CONNECT_HOST", "OP_CONNECT_TOKEN", "OP_SESSION", "OP_ACCOUNT")


def program():
    return next((p for p in PROGRAMS if os.access(p, os.X_OK)), None)


def main(argv):
    reference, account, key, prompt = argv
    # Only this key's own passphrase: never a PIN, a yes or a question of a server.
    if os.environ.get("SSH_ASKPASS_PROMPT") or key not in prompt or "passphrase" not in prompt.lower():
        return 1
    op = program()
    if op is None or not REFERENCE.fullmatch(reference) or account and not ACCOUNT.fullmatch(account):
        return 1
    environment = {k: v for k, v in os.environ.items() if not k.startswith(OTHER_SIGN_INS)}
    environment["OP_BIOMETRIC_UNLOCK_ENABLED"] = "true"
    master, slave = pty.openpty()

    def own_terminal():
        os.setsid()
        fcntl.ioctl(0, termios.TIOCSCTTY, 0)

    child = subprocess.Popen([op, "read", "--no-newline", *(["--account", account] if account else []), reference],
                             stdin=slave, stderr=subprocess.DEVNULL, env=environment, preexec_fn=own_terminal)
    os.close(slave)
    try:
        return 0 if child.wait(SECONDS) == 0 else 1
    except subprocess.TimeoutExpired:
        os.killpg(child.pid, signal.SIGKILL)
        child.wait()
        return 1
    finally:
        os.close(master)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]) if len(sys.argv) == 5 else 1)
