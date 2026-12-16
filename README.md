# Siteworthy

Check a public website for free or review saved care records with an agency invite.

In the beta, invited teams can ask Figaro, their read-only assistant, what their WordPress hosting server last recorded.

## What works today

Claude Code and Codex have read an agency server's saved inventory. You can ask
what is installed and how old the snapshot is. The first agency has rehearsed
two site imports. Neither site is running on that server yet. The lab has
tested backups and restores on sample sites.

Once connected, try these questions in a Siteworthy conversation.

- “What’s running here?” Figaro names the containers in the saved snapshot
  and separates running containers from stopped ones.
- “Why does everything show unknown?” Figaro explains which check is
  missing, what the other checks show and who can follow up.
- “What can you handle?” Figaro gives examples without reading the server.

You can start without an invite. Ask “Figaro, check my public site” and
give its hostname. The scanner checks security, speed, accessibility and SEO.
The plugin sends only the hostname to scan.siteworthy.dev when you request a
check. A scan gives no access to the server.

## Install for your client

**Returning with a private kit?** Keep the previous folder and client settings
for rollback. Ask your operator for the signed replacement and the steps to
verify and restore your installation. A newer server can arrive before the
public plugins. If you are unsure which source you use, check with your
operator before changing anything.

The installer below uses the public repository. Use it only if you chose
that source and it offers the release you need.

From a release kit that contains `install.sh`, use one command for your AI client.
The examples assume you unpacked the kit as `~/siteworthy`. The installer shows
the commands and installs into the selected client. Add `--dry-run` to preview.

| Client | Command | After install |
| --- | --- | --- |
| [Claude Code](#2-claude-code) | `sh ~/siteworthy/install.sh --clients claude-code --yes` | Start a new local `claude` session and type `/siteworthy` to open the optional pane. This command installs both plugins. |
| [Codex or ChatGPT desktop](#3-chatgpt-desktop-or-codex) | `sh ~/siteworthy/install.sh --clients codex --yes` | Start a new Codex session or restart ChatGPT desktop. |
| [Antigravity](#4-antigravity-app-cli-or-ide) | `sh ~/siteworthy/install.sh --clients antigravity --include-upcoming --yes` | Preview adapter. Use the local kit steps below if the public marketplace lacks it. |
| [Gemini CLI](#5-gemini-cli) | `sh ~/siteworthy/install.sh --clients gemini --include-upcoming --yes` | Preview adapter. Use the local kit steps below if the published extension is unavailable. |

An agency invite is for reading the agency's own server. If you have one,
[connect your computer](#1-connect). No invite is needed for a public scan.

| Other client | Install path |
| --- | --- |
| [OpenCode](#6-opencode) | Generate the config for your OpenCode version. Add it to your settings and check the connection. |
| [Hermes Agent](#7-hermes-agent-early) | Generate the MCP settings on the gateway host. The morning-note script has been tested offline. Live chat delivery is unverified. |
| [DeepSeek Harness](#8-deepseek-harness-dsh-early) | Generate the patch and pass it to `dsh web`. This developer preview connects the read-only tools. |

For an agent doing the install, see [AGENTS.md](AGENTS.md).

## Connect to your agency's Siteworthy server

This folder is the kit for a person on an agency's team. It connects your
computer to your agency's Siteworthy server so that Figaro, in Claude Code,
ChatGPT, Antigravity or Gemini CLI, can tell you how care is going for your
sites. The connection is read-only: nothing here can change a site or the
server.

If you are working on Siteworthy itself, the plugin's own documentation is
[siteworthy/README.md](siteworthy/README.md).

## Before you start

- A Mac or Linux computer. Windows is not covered yet.
- [Tailscale](https://tailscale.com/download) installed and signed in with your
  own account. The person who looks after the server shares that one machine
  with you; accept the share.
- Two things from that person: this folder, unpacked as `~/siteworthy`, and a
  small invite file. Keep the folder for connection checks and switching sites.

## 1. Connect

```sh
sh ~/siteworthy/connect.sh ~/Downloads/invite.txt
```

If `connect.sh` says `Not connected yet`, check with the server owner.
Send the public key and address privately only if the script printed
both lines and the owner still needs them. Keep keys and invites out of chat.

You can install the plugin now. A new session may start with
`Siteworthy (site-a): access not confirmed.` A failed check alone cannot
tell you whether the key is missing. In ChatGPT, Codex and Antigravity
the console labels samples for a made-up site.

After the owner confirms setup, run the same command again. A successful
check shows one line per site, like
`connected to site-a · siteworthy <version> · protocol 2025-06-18`.

If your invite has a server name, you can keep several servers on one
computer. Use a matching kit and plugin. A server called `north` appears
as `north` for one site, or `north-shop` and `north-blog` for two sites.
Each server gets its own key, host pin and SSH settings. Your shared
`~/.ssh/config` stays untouched. Connecting another server leaves the
current one selected. See [Switching sites](#switching-sites) to change it.

### Setting up the first owner before the reader exists

Only for a new tailnet reader, the owner may need a public key before
they can issue an invite. Confirm the four values with the owner and run
`sh ~/siteworthy/connect.sh --prepare-reader NAME SERVER_IPV4 PORT MEMBER_IPV4`.
Send just the public key line privately. This creates no connection and
grants no access. Keep the two key files and their `.pending` file together.

After the separately approved install, verify the new reader's host key
with the owner. Run `sh ~/siteworthy/connect.sh --finish-reader ~/Downloads/invite.txt`
on the same device with Tailscale running. Use the ordinary invite command
for later checks. Stop on a mismatch and leave the keys alone.

### What the script does for an invite without a server name

- Makes a key used only for this, `~/.ssh/siteworthy_agency_reader_ed25519`.
  The private half never leaves your computer and is never printed.
- Pins the server's identity, so your computer refuses anything else that
  answers at that address.
- Writes one connection per site under `~/.config/siteworthy/` and adds one
  `Include` line at the top of `~/.ssh/config`.
- Until a site answers, lists it in `~/.config/siteworthy/waiting`, so the
  plugin can say that your access is waiting. The first answer takes it out.

Run the same invite again to check access. If the name is taken or the
server identity changes, check with the person who invited you. Ask for a
new, distinct server name before adding a second server. Leave existing
keys and settings in place.

## 2. Claude Code

The commands here use the public repository. If you have a private kit,
keep using your operator's signed updates.

If you choose to migrate after verifying the public release, back up your kit
and settings first. Run `claude plugin marketplace list`. If
`siteworthy-claude` points to your old folder, run
`claude plugin marketplace remove siteworthy-claude` once. This removes its
installed plugins. The commands below reinstall both from the published copy.

```sh
claude plugin marketplace add masonjames/siteworthy-plugins
claude plugin install siteworthy@siteworthy-claude --scope user
claude plugin install siteworthy-console@siteworthy-claude --scope user
claude
```

The second install may say one option is not set. It is how states are drawn,
and the default is fine. A new session starts with a line like
`Siteworthy (site-a): ok`, or the waiting line until access works. Say
anything, for example "hello", and Figaro answers for that state.
Type `/siteworthy` to open the console. Ask Figaro "what needs me?".
If the pane is missing, check `/plugin` for both plugins and make sure local
[mods](https://code.claude.com/docs/en/plugins/mods/overview#turn-mods-on-or-off)
are allowed. You can still ask Figaro for a report through the connected
`siteworthy` plugin.

For a public installation, you can enable automatic updates in Claude Code.
Open `/plugin`, choose **Marketplaces**, select **siteworthy-claude**, and
turn on **Enable auto-update**. Start a new session to load a reported update.

If either plugin stays on an older version, check the installation source
and scope in `/plugin`. For a user installation from the public Git
marketplace, refresh the catalog and update both plugins. Refreshing the
catalog alone can leave both installed copies unchanged.

```sh
claude plugin marketplace update siteworthy-claude
claude plugin update siteworthy@siteworthy-claude --scope user
claude plugin update siteworthy-console@siteworthy-claude --scope user
claude plugin list
```

Check that both are enabled at the version in the public
[release record](https://github.com/masonjames/siteworthy-plugins/blob/main/RELEASE.json).
Restart Claude Code. If the versions differ, keep the current connection and
ask the operator to check both packages. For a private kit, use the
operator's signed update instead of these commands.

## 3. ChatGPT desktop or Codex

For a new install from the public Git marketplace, first check that it has
the release you need.

```sh
codex plugin marketplace add masonjames/siteworthy-plugins
codex plugin add siteworthy@siteworthy-agents
```

Restart ChatGPT and ask "Open the Siteworthy console." If your computer has no
`codex` command, tell the person who invited you.

ChatGPT runs a cached copy of the plugin. If you already use the public Git
marketplace and it has the new release, run this and restart ChatGPT:

```sh
codex plugin marketplace upgrade siteworthy-agents
```

If you choose to migrate from a folder to the public repository, verify
availability first. Back up your kit and settings before removing the old
registration. Keep the current registration for private updates.

```sh
codex plugin remove siteworthy@siteworthy-agents
codex plugin marketplace remove siteworthy-agents
codex plugin marketplace add masonjames/siteworthy-plugins
codex plugin add siteworthy@siteworthy-agents
```

## 4. Antigravity (App, CLI or IDE)

For the public repository, use this command once the adapter is published:

```sh
agy plugin install https://github.com/masonjames/siteworthy-plugins/tree/main/siteworthy
```

Or install from this unpacked folder:

```sh
agy plugin install ~/siteworthy/siteworthy
```

In the Antigravity App, **Siteworthy** opens in the side panel beside any chat
(ask Figaro `"Open the Siteworthy console."` or pick **Siteworthy** from the
side panel `+` menu) and full-width from **Plugins** in the left sidebar. New
sessions start with a bounded read-only status summary. Eight skills load on
demand (`/status`, `/care`, `/operation`, `/setup`, `/guardrails`, `/welcome`,
`/feedback` and `/tools`). In
Antigravity CLI (`agy`) and IDE, the same plugin connects the read-only MCP
tools and skills.

For a public install, rerun the public command once the adapter is published.
For a private kit, use your operator's verified replacement and rollback steps.

## 5. Gemini CLI

For a public installation, verify that the extension is available first.

```sh
gemini extensions install https://github.com/masonjames/siteworthy-plugins
```

Or link the unpacked folder to load all eight bundled skills in Gemini CLI.

```sh
gemini extensions link ~/siteworthy/siteworthy
```

Start a new Gemini CLI session and ask Figaro `"what needs me?"`. For a linked
folder, use the operator's signed replacement instructions. The command below
updates an existing GitHub install once the release is public.

```sh
gemini extensions update siteworthy
```

## 6. OpenCode

We checked the connection, tools and skills on Linux with a test reader
and no model. A question to Figaro on a Mac with a real reader is still
untested. Run `opencode --version` first.

For V2, print the settings for your kit.

```sh
sh ~/siteworthy/connect.sh --client opencode
```

For OpenCode V1, use the kit's renderer.

```sh
python3 -I -B ~/siteworthy/siteworthy/opencode/render_config.py --format v1 --kit-dir "$HOME/siteworthy"
```

Paste the block into `~/.config/opencode/opencode.json`. If you already have
settings, add just the `siteworthy` server and the kit's `skills/` path.
The launcher uses your existing Siteworthy connection. Keep your SSH key
out of these settings and never copy sign-in tokens between clients.

Run `opencode mcp list` and look for `siteworthy` with the state `connected`.
If OpenCode 2.x says `No MCP servers configured` on the first check,
wait a second and run the command once more. If the list is still empty
or the connection failed, check your config file and absolute launcher path.
When connected, start a new session and ask Figaro “what needs me?”

OpenCode should list each `siteworthy-*` skill in the kit's `skills/` folder once.
If you also use Claude Code, keep its marketplace plugin. Remove only extra
Siteworthy skills you copied or linked into `.claude/skills` or `.agents/skills`.

To update, unpack the new kit or pull `masonjames/siteworthy-plugins` again.
If the kit moved, print the block again and replace both paths. Start a new
OpenCode session.

## 7. Hermes Agent (early)

The MCP config block and morning-note script are tested offline; live Hermes
skill install, `curator lock` and chat delivery are not yet verified on a
Hermes host.

Sign in to Tailscale on the Hermes host. Run step 1 there as the account that
runs the gateway. This host needs its own reader key and its own member entry
on the server. Limit the chat gateway allowlist to people who may read care
data through the bot. Everyone in the delivery chat must also have access to
this site's care data.

```sh
sh ~/siteworthy/connect.sh --client hermes
```

Paste the block into `~/.hermes/config.yaml`. If you already have
`mcp_servers`, add the `siteworthy` entry under it. Keep its `tools.include`
list of all 11 read-only tools.

Install all eight skills from a release with the root `skills/` folder.
Lock each one with Hermes Curator so the agent cannot edit or
delete it. These `hermes skills` and `hermes curator` commands follow Hermes
documentation and are not yet verified against a live Hermes install.

```sh
for skill in siteworthy-status siteworthy-care siteworthy-operation \
             siteworthy-setup siteworthy-guardrails siteworthy-welcome \
             siteworthy-feedback siteworthy-tools; do
  hermes skills install "masonjames/siteworthy-plugins/skills/$skill" &&
    hermes curator lock "$skill"
done
```

For a weekday note at 9 a.m. New York time, set up the gateway's Telegram
home chat. Put this script in the Hermes profile and schedule it.

```sh
scripts=${HERMES_HOME:-"$HOME/.hermes"}/scripts
mkdir -p "$scripts"
cat > "$scripts/siteworthy-morning.sh" <<'SH'
#!/bin/sh
exec sh "$HOME/siteworthy/siteworthy/hermes/siteworthy-morning.sh"
SH
chmod 700 "$scripts/siteworthy-morning.sh"
hermes cron create '0 9 * * 1-5' --no-agent --script siteworthy-morning.sh \
  --timezone America/New_York --deliver telegram --name siteworthy-morning
```

The script runs `siteworthy-mcp --summary` for the current site. Quiet mornings
stay silent. Hermes sends attention notes and reader errors verbatim, without a
model.

## 8. DeepSeek Harness (dsh, early)

This developer preview connects the read-only MCP tools only. The patch was
tested on `dsh 0.2.2-rc.5`. Run these commands from your project folder.

```sh
sh ~/siteworthy/connect.sh --client dsh > ~/siteworthy/dsh.patch.yml
dsh web --patch ~/siteworthy/dsh.patch.yml
```

dsh strips environment variables that look like credentials. SSH uses the key
file from step 1. If your profile
omits Figaro's voice, append the kit's [Figaro instructions](siteworthy/dsh/AGENTS.md)
to the `AGENTS.md` in your working directory.

## Switching sites

Each session uses one reader. To see which connection the next session
will use, run `--current`. It checks the local settings without contacting
a server. Use `--use` only when you want to change the selection.

```sh
sh ~/siteworthy/siteworthy/bin/siteworthy-mcp --current
sh ~/siteworthy/siteworthy/bin/siteworthy-mcp --use site-b
```

After switching, restart your client and open a new chat. Confirm the
connection there before asking about a site. A local name identifies
your choice of reader. It does not establish which sites it covers.

## Voice preference (optional)

Add one optional line to `~/.config/siteworthy/connection` (or
`~/.config/siteworthy/connections/<name>`) to tune Figaro's reply style in
Claude Code and Antigravity sessions:

- `voice=terse` — strict short ASD-STE100 answers, facts and commands only.
- `voice=standard` — concise ASD-STE100 at about 80%, natural and direct.
- `voice=detailed` — full context, reasoning, and supporting evidence alongside facts.

If omitted, sessions start with no extra voice hint. Any other value is refused.
This preference stays local to your computer and is never sent over SSH.

**Claude Code only.** Installing Siteworthy leaves your output style unchanged.
To use Figaro's concise style for every reply in this project, including work
outside Siteworthy, open `/config` and choose Figaro as the output style.
Start a new session. To switch back, choose your previous style in `/config`
and start a new session.

## What a model provider sees

When Figaro reads, what it reads leaves your computer: the plugin lists and
versions of your sites, whether backups and restore checks are fresh, exposure
findings, and saved snapshots. It goes to the model provider your client is set
to use, because that provider's model is what writes the answer. Siteworthy does
not send it anywhere else.

Siteworthy recommends the providers behind the clients this kit ships for:
Anthropic (Claude Code), OpenAI (ChatGPT and Codex) and Google (Antigravity and
Gemini CLI). Others will be added as the weak-model eval run clears them. Your
agency decides which providers its team may use. If you are not sure which one
your client is set to, ask the person who invited you before you start.

## What to expect

- Figaro reads saved facts: what is installed, whether backups and restore
  checks are fresh, what changed this week. It cannot log in to a site, change
  one, or read its files.
- The access is yours. If you get a new computer, run step 1 there and send the
  new lines; do not copy the key across.
- Access has an end date, and the person who looks after the server can end it
  sooner. After that the check says `not connected`.

## Feedback and problems

Say "feedback" to Figaro in any client (in Claude Code, `/siteworthy:feedback`).
Figaro writes a short report: your words, the error, the plugin version, your AI
app, your computer kind and whether a server connection is set up. Site
addresses, server names, IP addresses and secrets are removed. You read every
line and send it yourself. Each report becomes a private issue that Mason reads.

For a security problem, choose security. Do not post it in Discord or GitHub.
See [SECURITY.md](SECURITY.md).

## If something is off

On a computer that uses Claude Code and Codex, run
`python3 -I ~/siteworthy/check-marketplaces.py` to list the Siteworthy
marketplaces in each client. Look for one member marketplace per client.
A duplicate member registration or an unreadable list needs attention.
The check expects the public repository, so it also flags a private folder.
Keep a verified private kit in place. The check only reads registrations
and lists a separate scan registration without verifying its source.

| You see | What it means |
| --- | --- |
| `not connected to <site>: SSH failed (...)` | Check connectivity, the host key and your access with the server owner. |
| `access not confirmed` at the start of a session | Ask the server owner to check access and the connection. Leave the key and host pin in place. |
| `~/.config/siteworthy/waiting is not a file this script wrote` | Something else is at that path. Move it away and run the command again. |
| `Your ~/.ssh/config is a link` | The script left your settings file alone. Add the line it printed as the first line. |
| `connection <site> already exists and is not from this invite` | You already have a connection with that name. Tell the person who invited you. |
| `this computer has a single connection file` | An older setup is in the way. Tell the person who invited you. |
| Siteworthy shows in ChatGPT but nothing opens, or Figaro says it has no Siteworthy tools | Restart ChatGPT and check which copy loaded. For a private kit, ask your operator to verify it. For a public install, see step 3. |

To remove everything: uninstall the plugins (`claude plugin uninstall siteworthy`,
`claude plugin uninstall siteworthy-console`, for ChatGPT
`codex plugin remove siteworthy@siteworthy-agents` and
`codex plugin marketplace remove siteworthy-agents`, for Antigravity
`agy plugin uninstall siteworthy`, and for Gemini CLI
`gemini extensions uninstall siteworthy`).

- In OpenCode, remove the `siteworthy` server and the kit's skill path.
- In Hermes, remove the job with `hermes cron remove siteworthy-morning`.
  Delete `siteworthy-morning.sh` from the profile's `scripts/` folder and
  remove the `siteworthy` entry under `mcp_servers`. For each installed
  skill, run `hermes curator unlock NAME` and `hermes skills uninstall NAME`
  with its installed name.
- For dsh, delete `~/siteworthy/dsh.patch.yml` and start dsh without the patch.
  Remove any Figaro instructions you added to `AGENTS.md`.

For an unnamed invite, remove `~/.ssh/siteworthy_agency_reader_ed25519`,
its `.pub` file, its connection files and the matching `Include` line in
`~/.ssh/config`. For a named server such as `north`, remove only
`~/.ssh/siteworthy_agency_reader_north_ed25519` and its `.pub` file,
`ssh-agency-reader-north.conf`, `known_hosts-agency-reader-north` and
the connections with `host=north.siteworthy-invite.invalid` under
`~/.config/siteworthy/`. Switch away first. Remove only those names from
`waiting` and leave the other connections in place. Ask the person who
invited you to revoke access on their side.
