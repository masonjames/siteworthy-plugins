"""Before a member plugin update, run in a separate terminal (#804)."""
import os
import subprocess
import sys


# Only these labels can reach the terminal. A helper may outlive its app.
CLIENTS = {
    "ChatGPT": (b"ChatGPT",),
    "Codex": (b"Codex", b"codex"),
    "Claude Code": (b"claude", b"claude-code"),
    "Claude Desktop": (b"Claude", b"claude-desktop"),
    "Antigravity": (b"Antigravity", b"antigravity", b"agy"),
}


def open_clients():
    if sys.platform not in ("darwin", "linux"):
        return None
    # comm excludes arguments. Include desktop apps without a terminal on macOS.
    args = ["/bin/ps", "-U", str(os.getuid())]
    if sys.platform == "darwin":
        args.append("-x")
    try:
        result = subprocess.run(args + ["-o", "comm="], stdin=subprocess.DEVNULL,
                                capture_output=True, check=True, timeout=5, env={"LC_ALL": "C"})
    except (OSError, subprocess.SubprocessError):
        return None
    if result.stderr or not result.stdout.strip():
        return None
    names = set()
    for line in result.stdout.splitlines():
        command = line.strip()
        name = os.path.basename(command)
        names.add(name)
        # A desktop helper can appear under the app bundle or by name alone.
        names.add(name.split(b" Helper", 1)[0])
        if b".app/Contents/" in command:
            names.add(os.path.basename(command.split(b".app/Contents/", 1)[0]))
    return [label for label, aliases in CLIENTS.items() if names.intersection(aliases)]


def main(argv):
    if argv:
        print("Usage: python3 -I -B client-handoff.py", file=sys.stderr)
        return 2
    clients = open_clients()
    if clients is None:
        print("Open clients unknown. Check your apps and terminals manually.")
    elif clients:
        print("Possible matches in your account")
        for label in clients:
            print("- " + label)
    else:
        print("No matching executable names found.")
    print("""
Names can miss sessions. Keep the installer's own checks in place.

Before quitting
Keep a separate terminal open. Save work and note your intended connection
privately. In a kit unpacked at ~/siteworthy, check the local selection with
  sh ~/siteworthy/siteworthy/scripts/siteworthy-mcp --current
If it differs or is unclear, stop. Exit affected CLI sessions and quit the
apps normally. Rerun this helper. Ask the operator about persistent matches.

After the operator verifies the installed plugin version
Repeat --current and stop on any change. Start a fresh chat in each updated
client. Copy this question and compare the answer privately.

Figaro, read only. Which connection is this session using? Say if unknown. Do not switch connections.

Only for a confirmed match, copy this question.

Figaro, read only. Use Siteworthy inventory_freshness once for this connection. Give the observation time, age and gaps, or say if unavailable. Do not switch or use past answers.

Check the visible console separately in each supported app.""")
    return 2 if clients is None else int(bool(clients))


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
