"""Which other site tools this computer's AI clients have (issue #1077).

  siteworthy-mcp --tools                     say which known tools are set up, client by client
  siteworthy-mcp --tools-remember <id>=no    keep the person's "do not offer <id> again"
  siteworthy-mcp --tools-remember <id>=ask   forget that answer

A plugin cannot ask its client which other plugins are installed. So this
reads, and never writes, the settings files that each supported client keeps
in the person's home folder. It matches what it finds against a closed
catalog (TOOLS) and prints fixed text only: a catalog name, a client name and
a kind. Server names, addresses, commands, environment values and tokens in
those files never reach the output, so a settings file can never put text
into the conversation.

The files show only what is set up on this computer. Connectors that a client
gets from its account, and servers set up for one project, are not in them;
the tools skill has Figaro add what it can see in the session itself.

To add a client (umbrella #890): add one row to CLIENTS with its label, its
settings files and a reader that returns (kind, name, address) entries.
To add a tool: add one row to TOOLS and its offer to skills/tools/SKILL.md.
"""

import importlib.util
import json
import os
import re
import sys

# The launcher runs from the installed plugin folder: write no bytecode there.
sys.dont_write_bytecode = True
_SPEC = importlib.util.spec_from_file_location(
    "siteworthy_launcher", os.path.join(os.path.dirname(os.path.abspath(__file__)), "summary.py"))
launcher = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(launcher)

PREFIX = "Siteworthy tools: "
# The closed catalog: id -> (name shown, words that name it, address hosts).
# A word matches a whole part of a plugin or server name ("cloudflare",
# "cloudflare-dns", "plugin:cloudflare:cloudflare"), never a substring of one.
TOOLS = {
    "cloudflare": ("Cloudflare", ("cloudflare",), ("cloudflare.com",)),
    "vercel": ("Vercel", ("vercel",), ("vercel.com",)),
    "github": ("GitHub", ("github",), ("github.com", "githubcopilot.com")),
}
PLUGIN, SERVER, EXTENSION = "plugin", "MCP server", "extension"
# The settings files are the person's own and may be large (~/.claude.json
# keeps history); a bigger file is not read.
LIMIT = 32 * 1024 * 1024
REMEMBER_FILE = "tools"
WORD = re.compile(r"[a-z0-9]+")
HOST = re.compile(r"^[a-z][a-z0-9+.-]*://(?:[^/@?#]*@)?([^/:?#]+)")


class Unreadable(Exception):
    """A settings file that exists but cannot be read or parsed."""


def read_file(path):
    """The file's bytes, None when it is not there, or Unreadable."""
    try:
        with open(path, "rb") as handle:
            data = handle.read(LIMIT + 1)
    except FileNotFoundError:
        return None
    except (OSError, ValueError):
        raise Unreadable() from None
    if len(data) > LIMIT:
        raise Unreadable()
    return data


def read_json(path):
    data = read_file(path)
    if data is None:
        return None
    try:
        value = json.loads(data.decode("utf-8"))
    except (UnicodeError, ValueError, RecursionError):
        raise Unreadable() from None
    if type(value) is not dict:
        raise Unreadable()
    return value


def servers(table):
    """(SERVER, name, address) for each entry of an mcpServers-style table."""
    if type(table) is not dict:
        return []
    found = []
    for name, server in table.items():
        address = server.get("url") if type(server) is dict else None
        found.append((SERVER, name, address if type(address) is str else None))
    return found


def enabled_plugins(settings):
    """(PLUGIN, "name@marketplace", None) for each plugin set to true."""
    table = settings.get("enabledPlugins") if settings else None
    if type(table) is not dict:
        return []
    return [(PLUGIN, key, None) for key, on in table.items() if on is True]


def claude_code(home):
    """Claude Code, and the Code tab of Claude desktop, which shares its
    settings: enabled plugins and user-scope MCP servers. CLAUDE_CONFIG_DIR
    moves both files when it is set."""
    base = os.environ.get("CLAUDE_CONFIG_DIR") or ""
    if not os.path.isabs(base):
        base = None
    settings = read_json(os.path.join(base or os.path.join(home, ".claude"), "settings.json"))
    state = read_json(os.path.join(base, ".claude.json") if base else os.path.join(home, ".claude.json"))
    if settings is None and state is None:
        return None
    return enabled_plugins(settings) + servers(state.get("mcpServers") if state else None)


def claude_desktop(home):
    """The Claude desktop app's own chat: MCP servers in its config file and
    installed desktop extensions (one folder each)."""
    folders = [os.path.join(home, "Library", "Application Support", "Claude"),
               os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.join(home, ".config"), "Claude")]
    found, seen = [], False
    for folder in folders:
        config = read_json(os.path.join(folder, "claude_desktop_config.json"))
        if config is not None:
            seen = True
            found += servers(config.get("mcpServers"))
        try:
            names = os.listdir(os.path.join(folder, "Claude Extensions"))
        except FileNotFoundError:
            continue
        except OSError:
            raise Unreadable() from None
        seen = True
        found += [(EXTENSION, name, None) for name in names]
    return found if seen else None


TABLE = re.compile(r'^\s*\[\s*(mcp_servers|plugins)\s*\.\s*("(?:[^"\\]|\\.)*"|[A-Za-z0-9_-]+)\s*\]\s*(?:#.*)?$')
OTHER_TABLE = re.compile(r"^\s*\[")
SETTING = re.compile(r'^\s*(url|enabled)\s*=\s*("(?:[^"\\]|\\.)*"|true|false)\s*(?:#.*)?$')


def codex_tables(text):
    """(kind, name, address) for each [mcp_servers.<name>] and enabled
    [plugins."<name>"] table. Only table headers and the `url` and `enabled`
    keys are read, so this needs no TOML library (macOS python3 is 3.9)."""
    found, current = [], None
    for line in text.splitlines():
        header = TABLE.match(line)
        if header or OTHER_TABLE.match(line):
            if current:
                found.append(current)
            current = None
            if header:
                name = header.group(2).strip('"')
                current = [SERVER if header.group(1) == "mcp_servers" else PLUGIN, name, None, True]
            continue
        setting = SETTING.match(line) if current else None
        if setting and setting.group(1) == "url" and setting.group(2).startswith('"'):
            current[2] = setting.group(2)[1:-1]
        elif setting and setting.group(1) == "enabled":
            current[3] = setting.group(2) == "true"
    if current:
        found.append(current)
    return [(kind, name, address) for kind, name, address, on in found if on]


def codex(home):
    """Codex, and ChatGPT desktop, which reads the same settings: MCP servers
    and enabled plugins in config.toml. CODEX_HOME moves the folder."""
    base = os.environ.get("CODEX_HOME") or ""
    data = read_file(os.path.join(base if os.path.isabs(base) else os.path.join(home, ".codex"), "config.toml"))
    if data is None:
        return None
    try:
        return codex_tables(data.decode("utf-8"))
    except UnicodeError:
        raise Unreadable() from None


# The supported clients, in the order they are named.
CLIENTS = (("Claude Code", claude_code), ("Claude desktop", claude_desktop), ("Codex", codex))


def words(name):
    return set(WORD.findall(name.lower()))


def host(address):
    match = HOST.match(address.lower()) if address else None
    return match.group(1) if match else ""


def matches(tool, kind, name, address):
    _, names, hosts = TOOLS[tool]
    # A plugin is named <plugin>@<marketplace>: only the plugin half names it.
    part = name.split("@", 1)[0] if kind == PLUGIN else name
    if words(part) & set(names):
        return True
    server = host(address)
    return any(server == h or server.endswith("." + h) for h in hosts)


def remembered():
    """The tool ids the person said not to offer again."""
    return launcher.small_marker(REMEMBER_FILE, lambda key, value: key in TOOLS and value == "no")


def report(home):
    """The fixed lines that say what was read and what was found."""
    read, absent, unreadable, entries = [], [], [], []
    for label, reader in CLIENTS:
        try:
            found = reader(home)
        except Unreadable:
            unreadable.append(label)
            continue
        if found is None:
            absent.append(label)
            continue
        read.append(label)
        entries += [(label,) + entry for entry in found]
    lines = [PREFIX + "settings read on this computer: " + (", ".join(read) or "none") + "."]
    if absent:
        lines.append(PREFIX + "no settings on this computer: " + ", ".join(absent) + ".")
    if unreadable:
        lines.append(PREFIX + "settings that could not be read: " + ", ".join(unreadable) + ".")
    said_no = remembered()
    for tool, (shown, _, _) in TOOLS.items():
        where = []
        for label, kind, name, address in entries:
            place = label + " " + kind
            if place not in where and type(name) is str and matches(tool, kind, name, address):
                where.append(place)
        line = PREFIX + shown + (" found: " + ", ".join(where) + "." if where else " not found.")
        if tool in said_no:
            line += " You said not to offer it again."
        lines.append(line)
    return lines


def remember(setting):
    """Keep or forget one answer in ~/.config/siteworthy/tools, with the
    launcher's file rules. Only catalog ids and `no` are kept."""
    tool, _, value = setting.partition("=")
    if tool not in TOOLS or value not in ("no", "ask"):
        launcher.fail("unsupported launcher arguments")
    home = os.environ.get("HOME", "")
    if not os.path.isabs(home):
        launcher.fail(launcher.UNSAFE + ": HOME is not an absolute path")
    path = os.path.join(home, ".config/siteworthy")
    try:
        if not os.path.lexists(path):
            os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
            os.mkdir(path, 0o700)
        directory = launcher.config_directory()
    except launcher.Refused as refusal:
        launcher.fail(str(refusal))
    except (OSError, ValueError):
        launcher.fail(launcher.UNSAFE)
    said_no = remembered()
    said_no.pop(tool, None)
    if value == "no":
        said_no[tool] = "no"
    try:
        if said_no:
            text = "".join(key + "=no\n" for key in sorted(said_no))
            launcher.replace_private(directory, REMEMBER_FILE, text.encode("ascii"))
        else:
            try:
                os.unlink(REMEMBER_FILE, dir_fd=directory)
            except FileNotFoundError:
                pass
    except OSError:
        launcher.fail("cannot keep the answer in ~/.config/siteworthy/tools")
    finally:
        os.close(directory)


def main(args):
    if args == ["--tools"]:
        home = os.environ.get("HOME", "")
        if not os.path.isabs(home):
            launcher.fail(launcher.UNSAFE + ": HOME is not an absolute path")
        for line in report(home):
            print(line)
        return 0
    if len(args) == 2 and args[0] == "--tools-remember":
        remember(args[1])
        return 0
    launcher.fail("unsupported launcher arguments")


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
