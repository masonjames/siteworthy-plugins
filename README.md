# Connect to your agency's Siteworthy server

This folder is the kit for a person on an agency's team. It connects your
computer to your agency's Siteworthy server so that Figaro, in Claude Code or
in ChatGPT, can tell you how care is going for your sites. The connection is
read-only: nothing here can change a site or the server.

If you are working on Siteworthy itself, the plugin's own documentation is
[siteworthy/README.md](siteworthy/README.md).

## Before you start

- A Mac or Linux computer. Windows is not covered yet.
- [Tailscale](https://tailscale.com/download) installed and signed in with your
  own account. The person who looks after the server shares that one machine
  with you; accept the share.
- Two things from that person: this folder, unpacked as `~/siteworthy`, and a
  small invite file. Neither holds a secret. Keep the folder where it is: the
  plugins run from it.

## 1. Connect

```sh
sh ~/siteworthy/connect.sh ~/Downloads/invite.txt
```

The first run prints two lines, a key and an address. Send both to the person
who invited you. It then says `Not connected yet`, which is expected: they have
to add your key on the server.

When they confirm, run the same command again. You should see one line per
site, like `connected to site-a · siteworthy <version> · protocol 2025-06-18`.

What the script does on your computer:

- Makes a key used only for this, `~/.ssh/siteworthy_agency_reader_ed25519`.
  The private half never leaves your computer and is never printed.
- Pins the server's identity, so your computer refuses anything else that
  answers at that address.
- Writes one connection per site under `~/.config/siteworthy/` and adds one
  `Include` line at the top of `~/.ssh/config`.

It is safe to run again, and it does not replace anything it did not write.

## 2. Claude Code

```sh
claude plugin marketplace add ~/siteworthy
claude plugin install siteworthy@siteworthy-claude --scope user
claude plugin install siteworthy-console@siteworthy-claude --scope user
CLAUDE_CODE_ENABLE_FUNCTION_HOOKS=1 claude
```

The second install may say one option is not set. It is how states are drawn,
and the default is fine. A new session starts with a line like
`Siteworthy (site-a): ok`. `/siteworthy` opens the console. Ask Figaro "what
needs me?".

## 3. ChatGPT desktop or Codex

```sh
codex plugin marketplace add ~/siteworthy
```

Restart ChatGPT, open the Plugins Directory, choose "Siteworthy" and install
**siteworthy**. Then ask "Open the Siteworthy console." If your computer has no
`codex` command, tell the person who invited you.

## Switching sites

Each session reads one site. To read another, switch and start a new session:

```sh
sh ~/siteworthy/siteworthy/bin/siteworthy-mcp --use site-b
```

## What to expect

- Figaro reads saved facts: what is installed, whether backups and restore
  checks are fresh, what changed this week. It cannot log in to a site, change
  one, or read its files.
- The access is yours. If you get a new computer, run step 1 there and send the
  new lines; do not copy the key across.
- Access has an end date, and the person who looks after the server can end it
  sooner. After that the check says `not connected`.

## If something is off

| You see | What it means |
| --- | --- |
| `not connected to <site>: SSH failed (...)` | Tailscale is off, your key has not been added yet, or your access has ended. |
| `Your ~/.ssh/config is a link` | The script left your settings file alone. Add the line it printed as the first line. |
| `connection <site> already exists and is not from this invite` | You already have a connection with that name. Tell the person who invited you. |
| `this computer has a single connection file` | An older setup is in the way. Tell the person who invited you. |

To remove everything: uninstall the plugins (`claude plugin uninstall siteworthy`,
`claude plugin uninstall siteworthy-console`), delete
`~/.ssh/siteworthy_agency_reader_ed25519*`, the files this script wrote under
`~/.config/siteworthy/`, and the `Include` line in `~/.ssh/config`.
