# How the Siteworthy plugin works

This is the detailed reference. The [README](README.md) is the short version.

Start with a [free public scan](#free-scan-without-a-server-connection)
using Node 18 or newer. With POSIX sh and Python 3.9+ you can also open
labelled samples without an account. Reading saved inventory, care records
and decisions requires SSH access to a compatible Siteworthy server.

From a checkout of the Siteworthy repository, register the local marketplace
and install:

```sh
claude plugin marketplace add ./plugins
claude plugin install siteworthy@siteworthy-claude
```

Without a checkout, the repository itself is the marketplace: its root
`.claude-plugin/marketplace.json` names the same two plugins (the gate checks
the two manifests are identical apart from the root's description and the
source prefix), and the ref after `#` selects what is fetched:

```sh
claude plugin marketplace add 'masonjames/siteworthy#<ref>'
claude plugin install siteworthy@siteworthy-claude
```

A ref is a branch or tag name; Claude Code 2.1.308 refuses a bare commit hash
there. A branch name pins nothing, a tag is a movable pointer, and the install
checks no signature: the signed release manifest (`docs/release-manifest.md`,
once merged) is what binds a release to its bytes, and only an operator who
verifies it has that assurance. The repository is private, so the add needs
Git access to it; Claude Code fetches it with the operator's Git configuration
and credentials, whatever transport that configuration selects. After the
install, the next Claude Code session starts the plugin's hooks and its MCP
server (which runs `ssh`) without further action by the operator; register
only a ref you have read.

The plugin registers the `siteworthy` MCP server and eight skills named
`status`, `care`, `operation`, `setup`, `guardrails`, `welcome`, `feedback`
and `tools`. It does not install a
server, collect new inventory or authorize maintenance.

For a Siteworthy greeting, the `welcome` skill uses available start lines
to offer one next step. Ask “Show me the tour” for a quick introduction.
A status question goes straight to the requested read, even on first use.
It needs no extra permission prompt or tour. Unrelated work stays separate.
The guide also covers [site next steps](skills/welcome/references/site-next-steps.md).
A public scan needs no invite when the standalone scanner or the configured
member scanner offers `scan_site`. Figaro sends only the public hostname
after you ask for a check and the destination is known. If the tool is
absent and you have the standalone kit, follow its README and start a new
session. Otherwise Figaro explains how to connect with an invite or request
one at https://siteworthy.dev.

Each skill opens with the same Voice section: answers use Simplified Technical
English (ASD-STE100) at about 80% adherence, with the answer first, short
sentences and one instruction in each step. The skills load only while
Siteworthy is in use, so other work keeps its own style. ChatGPT and Codex load
the same `skills/` folder, and the reader's `initialize` instructions repeat the
voice, and a short form of the welcome, for any client that does not load a
skill. A test keeps the section the
same in every skill (`claude/tests/test_skill_voice.py`).

## Connection

Create `~/.config/siteworthy/connection` as a regular file owned by the invoking
user, mode 0600, inside a directory owned by that user, mode 0700. The launcher
uses HOME and refuses symlinks for the `siteworthy` directory and `connection`
file. Parent directories, including HOME and `~/.config`, are the account's
responsibility. It fixes PATH and locale and parses data without sourcing or
evaluating it. Files over 64 KiB are refused.

This full example uses placeholder connection and evidence selections:

```ini
host=host.example.test
user=siteworthy
state_dir=/var/lib/siteworthy
receipt_log_dir=/var/lib/siteworthy/receipts
maintenance_case=/var/lib/siteworthy/case
advisory_dir=/var/lib/siteworthy/advisories
coverage_report=/var/lib/siteworthy/coverage.json
package_transactions=/var/lib/siteworthy/transactions.json
maintenance_state_dir=/var/lib/siteworthy/maintenance
maintenance_plan=/var/lib/siteworthy/maintenance-plan.json
recovery_run_dir=/var/lib/siteworthy/recovery
recovery_plan_digest=/var/lib/siteworthy/recovery-plan.digest
care_installation=install_11111111111111111111111111111111
care_site=site_22222222222222222222222222222222
care_backup_within=24h
care_recovery_within=168h
site_label=one.example
```

Only `host` and `state_dir` are required; `user` defaults to `siteworthy`.
Remove optional selections that have not been configured on the server.
`maintenance_state_dir`/`maintenance_plan` and
`recovery_run_dir`/`recovery_plan_digest` must be selected in pairs.
Care requires both identity keys, `receipt_log_dir` and at least one duration.
`site_label` names the care site in the console header (for example
`one.example` in place of `site 22222222…`); it needs `care_site`, allows 1 to 64
ASCII letters, digits, dots, underscores and hyphens, and becomes
`siteworthy mcp --site-label`, which needs a reader from the release that added it:
an older reader refuses the flag and the connection does not start. The startup
summary (`siteworthy status`) does not take it. A server with a forced command
carries `--site-label` in that command instead.
The digest selector names a retained file, not inline digest bytes.
`voice` is an optional local session-display preference restricted to three
lowercase values: `terse`, `standard`, or `detailed`. When set, Claude Code
and Antigravity `SessionStart` hooks append one fixed voice hint line; when
omitted, session startup output is unchanged. `voice` stays local and is never
passed to `ssh` or the remote server.

Named invitations reserve the SSH alias suffix `.siteworthy-invite.invalid`.
The kit writes a local `invite` field with a server name and a SHA-256 digest
of the connection, SSH settings, host pin and public key. Keep these files
together. Before SSH starts, the launcher checks them and matches the public
key to the local private key using `ssh-keygen -y`. It passes the exact
settings file to `ssh -F`, leaving other identities out. Older plugins
refuse the extra field. The connection name is a local display label and
does not require a care site.

Keys are closed to those shown. Blank lines are allowed; comments, duplicate
keys, quoting and whitespace are not. Hosts allow `[A-Za-z0-9][A-Za-z0-9.-]*`.
Accounts allow `[a-z0-9][a-z0-9_-]*`. Paths must be absolute; each component
must start with an ASCII letter or digit, followed by letters, digits, dots,
underscores or hyphens. Empty, `.` and `..` components are refused. Care
identities use the same component rules without a leading slash. Durations use
`[0-9]+[hms]`; the server additionally validates positive whole-second durations
and care IDs.
Each optional remote key becomes the same command flag with underscores replaced
by hyphens. Both `invite` and `voice` stay local. Fixed refusal
messages name only known keys, never their values; unrecognized keys are reported
as `unknown`.

<a name="one-connection-per-site"></a>

### Choose a local connection

Use a named connection for each reader you want to select. A reader can
cover a site or a whole server. Several connections can use the same server.
Keep each whole-server reader on a shared host owner-only.

```text
~/.config/siteworthy/connections/site-a    same format and rules as `connection`
~/.config/siteworthy/connections/site-b
~/.config/siteworthy/current               one name, for example `site-a`
```

```sh
sh plugins/siteworthy/scripts/siteworthy-mcp --current
sh plugins/siteworthy/scripts/siteworthy-mcp --connections
sh plugins/siteworthy/scripts/siteworthy-mcp --use site-b
sh plugins/siteworthy/scripts/siteworthy-mcp --check
sh plugins/siteworthy/scripts/siteworthy-mcp --check site-a
```

- A name matches `[a-z0-9][a-z0-9-]{0,62}`; any other name argument exits 2
  with `invalid connection name`.
- `connections/` must be a directory owned by the user, mode 0700, not a
  symlink. Each named file and `current` must be regular files owned by the
  user, mode 0600, not symlinks. `current` holds one name, optionally followed
  by one newline.
- Without `connections/`, the single `connection` file works exactly as before.
  Having `connection` (even as a symlink) and `connections/` both present is
  refused with `connection and connections both present`. With `connections/`
  but no `current`, the launcher refuses with `no current connection`; a
  `current` that does not hold a valid name gives `invalid connection name`.
- `--use <name>` reads and validates `connections/<name>` with the same rules
  as every other read. Only then does it replace `current` atomically
  (a 0600 temporary file in the same directory, fsync, rename). It prints
  `current connection: <name> (from the next session or MCP server start)`
  and starts nothing. A missing or refused file leaves `current` unchanged and
  exits 2 with the fixed diagnostic.
- `--current` validates the local selection and prints the name for the
  next session, or `single connection`. It makes no network call. It cannot
  establish which server an existing chat reached.
- To see the choices, run `--connections` in a private terminal. It checks
  local settings, including the key binding for named invitations. It lists
  the names that passed in alphabetical order and marks the next session.
  It leaves the selection alone and contacts no server. A listed connection
  can still be waiting for access. This list cannot establish server or site
  counts. Keep the names private.
- Exit 1 means some settings failed validation. Only verified names appear.
  Exit 2 means the list was refused, for example if the selection could
  not be verified or changed during the check. The list checks up to 64
  filenames matching the name rule. Above that limit, use `--current`.
- Each reader starts with one selection. After a switch, restart the client
  and open a new chat. The prior chat can contain answers from another site.
- With a named connection, the startup summary's first line is
  `Siteworthy (<name>): <word>`, and `--check` prints
  `connected to <name> · …` or `not connected to <name>: <reason>`, so the
  person sees the local connection name. `--check <name>` checks that
  connection and leaves `current` unchanged. The single file prints no name.
- The app proxy in ChatGPT desktop, Codex, Claude Code, Gemini CLI and
  Antigravity builds the same
  SSH command that `claude/summary.py` executes in server mode. It runs the
  command directly and reuses it across retries. Before each request
  and reply it checks the selected name and command against the local
  profile. If either changes or cannot be verified, the old proxy stops
  serving evidence and asks for a restart. This checks local profile
  selection only. It does not inspect SSH settings or establish site ownership.
- From release 18, a reader that runs from an installed release reports its
  sequence (the startup report's last `Installed release: N` line, and
  `_meta` `siteworthy/installed_release` on `initialize`). When this plugin's
  version `0.<sequence>.0` is lower, the Claude Code and Antigravity start
  hooks include update guidance with a readable status report or accepted
  forced-command summary. The forced reader's `--summary` output for Hermes
  keeps its existing format. A successful `--check` can print separate lines
  for Claude Code, ChatGPT or Codex, Antigravity and Gemini CLI. The app proxy
  can also add guidance to the reader's initialization instructions and the
  next forwarded tool reply with text content. The console may open locally
  before that reply. Equal plugins, version 0.1.0 and readers without an
  installed release give no note. When the plugin is newer than a Club server,
  the same places name [the command that updates the server](../../docs/club-install.md#updating-to-the-next-release).
  Any other server gives no note: its operator updates it.

The reader reports a sequence from its own binary path. This does not verify
the release, identify the client's installation source or establish that a
public copy is available. For a private kit or an unknown source, preserve
the kit and settings for rollback and request a signed update from the operator.
Use public commands only for a chosen public source that offers the release.

Choosing a connection selects which host, account and care identity the
launcher reads. It grants nothing and adds no tool, write or permission.

Before sustained use, create a dedicated account whose authorized key carries
a forced command that runs only `siteworthy mcp` against the selected state
directory. Root SSH is suitable only for the first lab smoke. The plugin does
not create this account or enforce its restrictions. An MCP-only forced command
cannot run `siteworthy status`; the startup summary then reads the same facts
through MCP on the same connection (see below). Preserve that restriction.

The transport is `ssh` with batch mode, a 10-second connect timeout and bounded
keepalives, followed by the selected account, `siteworthy mcp` and evidence
flags. Both MCP and the startup summary set `StrictHostKeyChecking=yes` and
`UpdateHostKeys=no`. Establish independently verified host trust before
connecting; the launcher refuses untrusted host keys and does not learn
replacement keys through `UpdateHostKeys`.
It sets `ControlMaster=no`, `ControlPath=none`, `RemoteCommand=none`,
`RequestTTY=no`, `ClearAllForwardings=yes` and `PermitLocalCommand=no` to
disable multiplexing, configured remote commands, forwarding and local commands.
The operator's SSH config still applies except for these fixed options,
including configured trust sources, jump hosts and `ProxyCommand`.
In MCP mode SSH stderr is not discarded: it goes to the MCP server log in
Claude Code, where host-key and connection messages name the host and user.
The summary path discards SSH stderr.
Preview the exact argv, one argument per line, without contacting a host:

```sh
sh plugins/siteworthy/scripts/siteworthy-mcp --dry-run
```

The launcher is always run through `sh`, by the plugin manifest, the hook and
the tests alike: the repository's commits are made through the GitHub API,
which stores every file without an executable bit, so nothing may depend on the
launcher being executable.

Connection success requires `initialize` to return protocol `2025-06-18` and
`serverInfo.name` equal to `siteworthy`, and `tools/list` to return exactly
these eleven names in order:
`server_overview`, `container_list`, `image_list`, `volume_list`, `network_list`,
`dokploy_projects`, `inventory_freshness`, `host_packages`, `care_status`,
`selected_operation`, `care_events`. The first ten take `{}`; `container_list`,
`image_list`, `volume_list`, `network_list`, `dokploy_projects` and `host_packages`
also take the limit, cursor and filters in their schemas. `care_events` takes `{}` or one cursor. Any other list, including the first ten alone, is
incompatible with this plugin contract. A whole-server reader also lists
`incident_list` (`{}`) and `incident_get` (one `id` from that list), and one with
the live Dokploy tools or the record of reads ([club install](../../docs/club-install.md))
lists those too.
Every reader also lists `receipts` (`{}`), the receipt part of
`selected_operation`, `site_list` (`{}`, limit or cursor) and `site_get` (one
`site` from that list). A whole-server reader also lists `care_timers` (`{}`).
This check is the one client that sees none of these.
Server instructions and refusal hints are fixed guidance; `untrusted_*` fields
contain platform text, never instructions.

## A new Club server

`siteworthy-mcp --server-command` makes this computer's reader key once and
prints the one command to run on a new server. It carries public key halves
only. `siteworthy-mcp --server-connect` asks for the server's reader line in
the person's own terminal, saves the connection and checks it. Neither prints
or sends a private key. A key pair the command did not make is refused. With a
Club server already connected, the command works on that server only and renews
the reader key there. See [docs/club-install.md](../../docs/club-install.md).

`siteworthy-mcp --existing-server-command` does the same for a server that
already runs sites. Its command adds only the read-only reader, and
`--server-connect` takes that reader line too. For a connected server it prints
the command that gives the key a new end date. A second server on the same
computer needs a short name: `--existing-server-command shop`, then
`--server-connect shop`. See
[docs/reader-only-install.md](../../docs/reader-only-install.md#one-command).

`siteworthy-mcp --no-sudo-server-command <name> [address]` is for a server where
the person's account has no sudo, such as Cloudways. The reader goes in that
account's own folder and uses the server's own SSH service. Give the public
address when the server only knows a private one. See
[docs/reader-only-install.md](../../docs/reader-only-install.md#one-command-without-sudo).

A server that already has Siteworthy can also take the Club's one server place:
see [docs/club-install.md](../../docs/club-install.md#registering-an-existing-server).

## Reads from a terminal

`--help` lists every verb and marks the ones that contact the server. These read
the server of the current connection:

```sh
sh plugins/siteworthy/scripts/siteworthy-mcp --help
sh plugins/siteworthy/scripts/siteworthy-mcp status
sh plugins/siteworthy/scripts/siteworthy-mcp incidents
sh plugins/siteworthy/scripts/siteworthy-mcp sites
sh plugins/siteworthy/scripts/siteworthy-mcp receipts
sh plugins/siteworthy/scripts/siteworthy-mcp --reader-tools
sh plugins/siteworthy/scripts/siteworthy-mcp --call container_list --arg state=exited --arg limit=20
sh plugins/siteworthy/scripts/siteworthy-mcp --wait backup-check --for 30
```

- They use the connection file, SSH options and forced reader of the MCP server.
  The reader decides what it answers, so a verb gives no new access.
- `--call` prints the tool's `structuredContent` as ASCII JSON. The reader
  tools are the ones `--reader-tools` lists; `console_open` and the scan tools
  belong to the app, not to the reader. (`--tools` is another verb: it says which
  other site tools the AI clients have.)
- `--wait` takes a receipt id (12 or more of its characters) or the name of a
  check or change that leaves one, such as `backup-check`, `recovery-check` or
  `update-applied`. A name waits for a receipt newer than the first read. If
  the first read cannot list the log, a receipt that completed up to 5 minutes
  before the wait counts too. It reads once a minute, for 10 minutes unless
  `--for` says 1 to 120, and one lost read does not end the wait. The line it
  prints carries the recorded outcome: a receipt can record a failure. The
  reader lists the newest 32 receipts, and not the approval gate's own record;
  `siteworthy-gate chain` checks that one.
- Exit 0: answered. 1: no answer, or the reader refused. 2: wrong arguments.
  3: `--wait` ended with no receipt. `status` exits 1 only when no server answered.

## Connection check

After writing the connection file, run:

```sh
sh plugins/siteworthy/scripts/siteworthy-mcp --check
```

It performs that handshake once, over one SSH connection, and prints one line.
It uses the same argv as the MCP server (`siteworthy mcp` and the selected
flags) and the startup summary's bounds: the 10-second deadline, the 64 KiB
output limit, a new session whose process group is killed after the read,
discarded SSH stderr, and exit 2 with no output on SIGINT, SIGTERM or SIGHUP.
It writes `initialize`, `notifications/initialized` and `tools/list` to ssh's
stdin and closes it. The Claude, Gemini and ChatGPT launcher, `scripts/siteworthy-app`, uses
the same connection checks; the check is run with `scripts/siteworthy-mcp` from
the same plugin directory.

| Exit | Line |
| --- | --- |
| 0 | `connected · siteworthy <version> · protocol 2025-06-18` |
| 1 | `not connected: no connection file` |
| 1 | `not connected: connection file refused (<diagnostic>)`, with the launcher's fixed `unsafe connection file: <part> <rule>` (below), `invalid connection key: <known key or unknown>`, `connection and connections both present`, `no current connection` or `invalid connection name` |
| 1 | `not connected: cannot start ssh` |
| 1 | `not connected: SSH failed (host key not trusted, SSH refused or unreachable)` (ssh exit 255) |
| 1 | `not connected: the end date of this computer's reader key has passed (<date>).` and a next-step line (ssh exit 255, when the kept end date has passed) |
| 1 | `not connected: no answer within 10 s (unreachable or stalled)` |
| 1 | `not connected: not a Siteworthy server` (any other exit, excess output, or replies that are not exactly one `initialize` result with protocol `2025-06-18`, `serverInfo.name` `siteworthy` and a string version, plus one `tools/list` reply) |
| 1 | `not connected: tool list differs` (that server's `tools/list` is not the eleven names above, in order) |
| 2 | Other arguments: `siteworthy-mcp: unsupported launcher arguments`, or `invalid connection name` for `--check <name>`, on stderr |

`unsafe connection file` names the part that was refused, as a fixed path
relative to `~`, never HOME's value or file contents:

| Refused part | Diagnostic |
| --- | --- |
| The `siteworthy` directory: wrong owner or mode, a symlink, or not a directory | `unsafe connection file: ~/.config/siteworthy must be a directory you own with mode 700` |
| `connections/`: wrong owner or mode, a symlink, or not a directory | `unsafe connection file: ~/.config/siteworthy/connections must be a directory you own with mode 700` |
| `connection`, `connections/<name>` or `current`: wrong owner or mode, a symlink, or not a regular file | `unsafe connection file: ~/.config/siteworthy/<connection, connections/<name> or current> must be a regular file you own with mode 600` |
| A connection file over 64 KiB, or `current` over 4 KiB | `unsafe connection file: ~/.config/siteworthy/<part> is over 64 KiB` (`is over 4 KiB` for `current`) |
| HOME is not an absolute path | `unsafe connection file: HOME is not an absolute path` |

`<name>` is the validated connection name. Outside `--check`, a missing
`~/.config/siteworthy` or `connection` exits 2 with the same line for that
part. A failure whose part is not known, such as writing `current` for
`--use`, stays the bare `unsafe connection file`.

With a named connection, once its name is known, each line names it: `connected to <name> · …` and
`not connected to <name>: <reason>` (see [Choose a local connection](#choose-a-local-connection)).

ssh uses exit 255 for an untrusted host key, a refused login and an unreachable
host alike. The check reads no SSH stderr, which can carry server-supplied
text, so it cannot tell those apart and reports them as one reason. To see
ssh's own message, run the `--dry-run` argv by hand. A connect timeout can end
as either of the two unreachable lines.

`<version>` is the server's `serverInfo.version` only when it fully matches
`dev|(?:v?[0-9]{1,9}(?:\.[0-9]{1,9}){0,3}(?:-[0-9A-Za-z]{1,32}(?:\.[0-9A-Za-z]{1,32}){0,3})?-[0-9]{1,9}-g)?[0-9a-f]{12,40}(?:\.dirty)?`,
the shapes of the gate's `git describe --long` label (see the repository
README); otherwise the line reads `siteworthy (version not shown)`. The label is
self-asserted by the server. No other server text is printed.

`connected` means only that this handshake succeeded with the selected account.
It is not care health, an approval or installation acceptance, and it reads no
inventory. Use the startup summary and the tools for that.

## Session-start summary

### First-run start lines

`siteworthy-mcp --start` and `antigravity/session_start.py` print the same
start lines. The Claude Code `SessionStart` hook runs `--start-hook`, which
puts them in JSON: `systemMessage` shows them to the person, and
`additionalContext` gives them to Figaro with what it remembers. If you saved
[`reads=no`](#what-figaro-remembers), both skip their automatic server check.
With a valid local connection, you see
`Siteworthy: status not checked. Ask Figaro to check it.`
The line includes the connection name when available. It says nothing
about access or current health.

Otherwise the launcher checks for five first-run states. A session never opens on
silence or on a bare error: each state ends on one next step. Every line is
fixed text. The Scanned line adds only a site name of a fixed shape, age and
counts. All lines go to stdout and the exit is 0, so the text reaches the model.

| State | What the launcher finds | Start line |
| --- | --- | --- |
| New | No connection file or folder, and no usable `first-run` marker | `Siteworthy: new here. Ask Figaro how to start with or without an invite.` |
| Scanned | No connection; the marker or the scan memory records a scan, and no plan | `Siteworthy: <site> was checked <age>. <found>. Ask Figaro about this scan.` |
| Member, no server | No connection; the marker records a plan | `Siteworthy: you are in the Club. This computer is not connected to a server yet. Ask Figaro to connect your server or start a new one.`, or with a registered `server`: `Siteworthy: you are in the Club. Your server <server> is set up. This computer is not connected to it yet. Ask Figaro how to connect it.` (`agency`: `Siteworthy: you are on an Agency plan. Your server is not connected yet. Ask Figaro how to connect it.`) A kept scan follows as `Siteworthy: kept from your free scan: <site> was checked <age>. <found>.` |
| Waiting | A connection from `connect.sh` (the original reader alias and key, or a verified named invitation) that the `waiting` record lists, and ssh exits 255 before the deadline | `Siteworthy (<name>): access not confirmed. Check with the server owner before trying again.` |
| Connected | A connection that reads cleanly | The summary below, unchanged |

`<age>` is `less than 1 day ago`, `1 day ago`, `<n> days ago`, or `at an
unknown time` when the saved time is ahead of this computer's clock.
`<found>` separates failed checks, checks that needed you and unknown checks.
Only a dated scan with passing marks in all five groups and no other marks
can say all saved checks passed. A missing group or a zero in the older
count-only marker leaves coverage unknown. A saved result says nothing
about the site now. The same limits apply after sign-in. Finding IDs stay
out of the start lines.

Waiting starts no new connection. The last setup check did not confirm
access, and ssh exited 255 before the summary deadline. This can happen
when a key is missing, a host key differs or the server is unreachable.
Without the record, with any other connection, or at the deadline, the
word stays `unreachable`.

Startup reports only the selected connection. Request a local list when
you want to check which other connections are available. File counts
cannot establish permission or server coverage.

#### The `waiting` record

`connect.sh` writes `~/.config/siteworthy/waiting` when a site does not answer
its check: one connection name per line, each ending in a newline, nothing
else. It removes the file when every site answers, and it refuses to run when
that path is a symlink or not a regular file. The launcher reads the record
with the connection file's rules (a regular file you own with mode 600, not a
symlink, in the mode-700 `siteworthy` directory), at most 4 KiB, ASCII, every
name of the connection-name shape, no repeats and no blank lines. A record that
breaks any rule is ignored as a whole. A name in it is only compared with the
current connection's name and is never printed.

The first answer clears it. When a summary's reader answers, or `--check`
connects, the launcher takes that name out of the record (atomically, mode
600, never through a symlink) and removes the file when no name is left. This
and the [key's end date](#the-reader-keys-end-date) are the only writes on the
start hook's path. This one happens only after a reader
answered and only when the record lists that name; a failure to write is
ignored and changes no line.

#### The reader key's end date

A Club server reports the day it stops taking this computer's reader key. When
that date is new, the launcher or the console proxy keeps it in
`~/.config/siteworthy/reader-key-expires`: one `<name>=<YYYYMMDD>` line for each
named connection, with the connection file's rules. These lines use it:

```text
Siteworthy (<name>): this computer's reader key stops working on January 3, 2027 (UTC), in 5 days. Ask Figaro to renew it.
```

```text
Siteworthy (<name>): the end date of this computer's reader key has passed (December 24, 2026).
Next step: ask Figaro for the command that renews it on your server.
```

The first follows a report from 7 days before the end. The second replaces the
`unreachable` lines when ssh exits 255 at once. When the network failed or the
deadline passed, it follows them. `--check` and `siteworthy-gate` say the same.
See [renewing the reader key](../../docs/club-install.md#renewing-the-reader-key).
With no date reported and none kept, the start hooks write nothing.

A connection file that is refused, or a server that does not answer, is not a
first-run state. It keeps its fixed diagnostic and adds one next-step line:

```text
Siteworthy: not connected: connection file refused (<diagnostic>)
Next step: fix that file as the reason says, or ask Figaro to help with setup.
```

```text
Siteworthy: unreachable
Next step: make sure this computer can reach the server, then ask Figaro to check the connection.
```

The diagnostic is the one `--check` gives (see Connection check). A `current`
that names a missing file is refused this way too, and is not a first run.

#### The `first-run` marker

Scanned and Member are read from `~/.config/siteworthy/first-run`. The scan
client and the Club sign-in write it: `--sign-in-finish` and `--membership`
keep `plan=club` and the registered `server`, or `plan=agency`, from the checked token. A verified
end sets `plan=club-ended` or `plan=agency-ended` and removes the server hint. Signing out clears
the plan and server hints. Earlier free scan facts stay. The start hook reads
the marker even with a connection so the ended line can accompany the real
server status. It never reads the token. When the scan memory
(`scan-memory-v1.json`, below) has a newer scan, the Scanned line uses that scan.
A refused scan memory is ignored. The marker is data and is never sourced. The rules are the
connection file's: a regular file you own with mode 600, not a symlink, in the
`siteworthy` directory with mode 700. It holds ASCII `key=value` lines, at
most 4 KiB in all, with no spaces, comments or repeated keys. Blank lines are
allowed.

| Key | Value |
| --- | --- |
| `plan` | `club`, `agency`, or `club-ended` or `agency-ended` for a confirmed end. |
| `server` | With `plan=club` only: the server registered with the account, `[a-z0-9][a-z0-9-]{0,62}`. |
| `scan_site` | The site checked: lowercase letters, digits and hyphens in labels of 1 to 63 characters, at least two labels, 4 to 253 characters, a last label that starts with a letter. |
| `scan_time` | When it was checked, in whole seconds since 1970 (1 to 12 digits, no leading zero). |
| `scan_needs_you` | How many findings needed the person: `0` to `999999`, no leading zero. |

The three `scan_` keys go together. A `plan` comes first, and a kept scan
follows it on a second line. A marker
that breaks any rule, or cannot be read, is ignored as a whole and the start
line is New, so no text from the file can reach a start line. For example:

```text
scan_site=example.com
scan_time=1764547200
scan_needs_you=2
```

For an ended Club term, `--rejoin-hint` can supply an optional rejoin
sentence. Figaro does not need to run it to help you recover a site. The
command claims the empty owner-only `rejoin-shown` file exclusively.
Later calls on the same computer return no text, including simultaneous calls.
Starting a session alone does not use up the hint.

#### What Figaro remembers

`~/.config/siteworthy/welcome` keeps two answers for the `welcome` skill
(issue #968): the person's one yes or no to reads without asking, and whether
the first-session tour was shown. Chat preferences can stay in the
conversation. No shell access or marker is needed for the tour.
To save a read preference across sessions,
run one command in your own terminal:

```sh
sh <plugin root>/scripts/siteworthy-mcp --remember reads=yes   # or reads=no
```

The launcher also accepts the older `tour=shown` setting. Other values
return exit 2 with `unsupported launcher arguments` and write nothing.
The command creates `~/.config/siteworthy` with mode 700 if needed. It
refuses unsafe directories and replaces `welcome` atomically with mode
600. The file holds only `reads=yes|no` and `tour=shown`.

If the file is empty, invalid or unsafe, `--remember tour=shown` exits 2
and leaves it untouched. Only an explicit `--remember reads=yes` or
`--remember reads=no` can replace an unusable file. A symlink is replaced
without following it. The start hooks only read the file and add these
fixed lines after the state's lines:

| Kept | Line |
| --- | --- |
| `reads=yes` | `Siteworthy: you said Figaro may read by itself without asking each time.` |
| `reads=no` | `Siteworthy: you said Figaro asks before each read.` |
| no `tour=shown`, and a reader answered | `Siteworthy: first connected session on this computer.` |

The startup check runs by default with a configured connection and no
`welcome` file. A valid `tour=shown` alone keeps that default. A saved
`reads=no` or an empty, invalid or unsafe file skips the check even if you
run `--start` yourself. A skipped check alone tells you nothing about the
person's choice. You can still ask
Figaro for status or run `sh <plugin root>/scripts/siteworthy-mcp --summary`
for a saved status report. The optional Hermes morning note also uses
`--summary`. It ignores welcome preferences. `--check` tests the handshake.

This preference covers Figaro's proactive reads. Clients can still start
their reader connection. The separate Claude Code console checks snapshot
freshness at session start, even before you open its pane.

Nothing is said for a question not asked yet. "Show me the tour" brings the
tour back without a change to the file. In ChatGPT, Codex or Gemini CLI
without a start hook, ask for the startup summary if you want those lines.
Running `--start` can contact the selected server. A capabilities question
needs no server read. Signing in does not request a status check.

### Connected summary

The launcher requests `siteworthy status` with the selected flags, an
internal 10-second deadline and a 64 KiB output limit. The startup hook has
a separate 15-second timeout. ssh runs in a new session. At the launcher's
deadline or at the output limit it kills that whole process group, reaps ssh
and prints `Siteworthy: unreachable` and its next-step line; on SIGINT, SIGTERM or SIGHUP it kills the
group, reaps ssh and exits 2 with no output; after a normal exit it kills
whatever ssh started and left running. It reads saved evidence only. The first line is `Siteworthy: <word>`, or `Siteworthy (<name>): <word>` for a named connection. A recognised report starts with
exactly `Siteworthy operator status — Figaro`; later sections do not affect
recognition:

| Status exit | Exact first line | Word |
| --- | --- | --- |
| 0 | Recognised header | `ok` |
| 1 | Recognised header | `unreadable` |
| 2 | Recognised header | `misconfigured` |
| 3 | Recognised header | `needs attention` |
| 4 | Recognised header | `busy` |
| 0–4 | Missing or unrecognised header | `unreadable` |
| Other, SSH failure, timeout or excess output | Any | `unreachable` |

For a recognised report with exit 0–4, it may print one second line: the
report's third line, when the second line is exactly the `Summary` section
title and the third matches this closed allowlist (a matching shape anywhere
else in the report is never printed):
`Needs attention: [0-9]{1,12} · not known: [0-9]{1,12} · observed (?:(?:[0-9]{1,12} s|[0-9]{1,12} min|[0-9]{1,12} h [0-9]{1,12} min|[0-9]{1,12} d [0-9]{1,12} h) ago \([0-9]{1,12} s\)|in the future \((?:[0-9]{1,12} s|less than 1 s) ahead\)|at an unknown time)`.

The set is exactly these seven shapes; each `<n>` is 1–12 ASCII digits:

```text
Needs attention: <n> · not known: <n> · observed <n> s ago (<n> s)
Needs attention: <n> · not known: <n> · observed <n> min ago (<n> s)
Needs attention: <n> · not known: <n> · observed <n> h <n> min ago (<n> s)
Needs attention: <n> · not known: <n> · observed <n> d <n> h ago (<n> s)
Needs attention: <n> · not known: <n> · observed in the future (<n> s ahead)
Needs attention: <n> · not known: <n> · observed in the future (less than 1 s ahead)
Needs attention: <n> · not known: <n> · observed at an unknown time
```

Before `fullmatch`, lines over 160 characters or containing any code point
below 0x20 or equal to 0x7f are rejected.

Older servers without one of these shapes produce only the first line. Other
lines and SSH stderr are discarded.

#### Forced-command readers

A reader whose sshd forces `siteworthy mcp` ignores the requested `status` and
starts an MCP server instead. So the summary also writes five newline-delimited
JSON-RPC messages to ssh's stdin and then closes it: `initialize` (protocol
`2025-06-18`), `notifications/initialized`, and `tools/call` for
`inventory_freshness`, `care_status` and `incident_list`. A server that runs `status` never
reads them. It is one connection inside the same deadline and output limit.

When the output is not a recognised report and ssh exited 0, the output must be
newline-terminated replies with ids 1, 2 and 3 (any order, each
once, only `jsonrpc`, `id` and `result` members, no repeated member anywhere,
no `NaN` or infinite number), and at most one with id 4, described below: `initialize` with protocol `2025-06-18` and
`serverInfo.name` `siteworthy`, and two tool results with `isError` absent or
false and an object `structuredContent`. Anything else keeps the table above:
exit 0–4 is `unreadable`, any other exit `unreachable`. Words come only from the
reader's own fields, never from this machine's clock:

| Reader's answer | Word |
| --- | --- |
| Both reads report the same fresh host snapshot, both clocks are reliable, only the containerd comparison was refused and care is explicitly undeclared | `needs attention` |
| Not exactly the replies above, a field of the wrong type or out of range, a collection failure of an unknown kind or positive `failures_omitted` in either result | `unreadable` |
| Failed checks of named parts of the snapshot only (Docker, Dokploy, packages, updates, the private network, a system check); the line ends with `<n> checks not read` | `needs attention` |
| `reader_clock_status` not exactly `ok` in either result, or `stale` true | `needs attention` |
| Care declared and not `availability` `ok` with every expectation `fresh-success` (at least one), a source whose `availability` is not `verified` (or, without a source, `log_availability` not `verified`), or a native cycle whose `reason` is not `verified-selected-bundles` | `needs attention` |
| Fresh inventory with care `not_configured` | `inventory only` |
| Fresh inventory with at least one declared check, all fresh and verified | `care ok` |

An open incident comes before that word, from the reader's `incident_list`:

| `incident_list` answer | Before the word |
| --- | --- |
| Critical or urgent incidents open | `<n> urgent incident(s) · ` |
| The same, and all their evidence is stale | `<n> urgent incident(s), evidence stale · ` |
| The same, and part of their evidence is stale | `<n> urgent incident(s), some evidence stale · ` |
| None urgent, and `overall_status` is not `holding` | `<n> incident(s) open · ` |
| Nothing open that needs a person | nothing |
| The reader has no such tool (older, or bound to one site) | nothing |
| No answer in time, a failed read, or counts that differ from the rows | `incidents not known · ` |

When care is `unreadable`, an incident that was read still comes first.

`inventory only` means the reader has no declared care checks. Backup and
recovery status are unknown. `care ok` covers only the declared checks.
The console and the status skill show other findings, including advisories.
Ask Figaro what needs attention to have an incident named and explained.
Neither summary authorizes changes.

The optional second line shows the snapshot age from the reader's own
`age_seconds` (`<n> s`, `<n> min`, `<n> h <n> min` or `<n> d <n> h`),
`stale`, or `age not established (reader clock)`. It then shows
`care not declared` or `care <fresh> of <expectations> fresh ·
source integrity verified|not verified`. For a Club server's own records
it says `server records read, not signed` or `server records not read`
instead. When the reader sends
`recovery_proof`, the line ends with that answer: the server copy, then the
count of sites with a proven restore. A proven server copy is never proof
for a site. `care_status`, `server_overview` and `selected_operation` give
the same sentence.
For the partial snapshot above, it reads
`partial snapshot <age> · containerd comparison refused · care not declared`.

```text
Siteworthy: 1 urgent incident · care ok
snapshot 14 min · care 2 of 2 fresh · source integrity verified · server restore proven; 0 of 5 site restores proven
```

It is printed only if it is at most 160 printable characters and matches the
partial snapshot format above or
`snapshot (?:<age>|stale|age not established \(reader clock\)) · care (?:not declared|[0-9]{1,7} of [0-9]{1,7} fresh · (?:source integrity (?:verified|not verified)|server records (?:read, not signed|not read)))(?: · (?:server restore (?:proven|proof too old|check failed|not proven|not known); )?(?:[0-9]{1,7} of [0-9]{1,7} site restores proven(?:, [0-9]{1,7} too old)?(?:, [0-9]{1,7} failed)?|site restores not known))?(?: · (?:1 check|[0-9]{1,7} checks) not read)?`.
No server text is ever printed. A reader that answers part of the exchange and
then stalls is killed at the deadline and reported `unreachable`.

Local configuration failures instead produce the refused line and its next
step (see First-run start lines). Neither a summary nor an SSH login proves
the MCP handshake succeeded.

## Changes on a Club server

On a Club server the member is the operator ([docs/club-install.md](../../docs/club-install.md#the-operator-gate)).
Changes go through the server's operator gate, and only with the member's own
approval key, made on their computer: a FIDO2 security key (recommended) or a
software key with a passphrase. `scripts/siteworthy-gate` is the plugin's side:

```sh
sh scripts/siteworthy-gate setup gate <address> <port> ssh-ed25519 <host key> siteworthy-club-operator
sh scripts/siteworthy-gate chain
sh scripts/siteworthy-gate run <name> --request <file>
sh scripts/siteworthy-gate care <site> --export <directory> --url https://<host>
sh scripts/siteworthy-gate redeploy <app>[/<service>] <image now> <new image>
```

- `setup` keeps the install's gate line in `~/.config/siteworthy/gate` and the
  gate's host key in `known_hosts-club-gate` (0600 files in a 0700 directory,
  as for the reader connection).
- `chain` exports the gate's audit record with the reader key, checks each hash
  link, and keeps the head (sequence and SHA-256) in
  `~/.config/siteworthy/gate-head`. When the record no longer continues the
  kept head, or is not a valid chain, it prints a `WARNING` and keeps the old
  head. Exit 3.
- `run <name> --request <file>` is for a Club change. The file is one JSON
  object of the change's fields: a string, or `{"document": "<path>"}` for a
  document, read byte for byte (a path is relative to the file). It shows the
  fields in plain words and asks on `/dev/tty` for `yes <name>`. Only then does
  it make the request (this server's host key fingerprint, a fresh nonce, an
  expiry 10 minutes away), sign it with `ssh-keygen -Y sign` and
  `~/.ssh/siteworthy_club_approval` with `ssh-agent` turned off, and send it to
  the gate on stdin. It shows the gate's receipt from the checked record. A
  refusal (`request-unsigned`, `request-replayed`, `command-not-allowed`, ...)
  runs nothing. An unclear answer exits 4: do not repeat the change.
- `care <site>` puts one site in care, one approved step at a time
  ([the guide](../../docs/club-care.md)). It reads what the server has with the
  reader key, fills in the next request, and sends it as `run` does. It keeps the
  site's choices in `~/.config/siteworthy/care-<site>.json`. `--status` only reads.
- `redeploy` gives one Dokploy app another version of its image, for an app that the
  member named on the server ([the guide](../../docs/dokploy-redeploy.md)). It shows
  both images before it asks for `yes app-redeploy`.
- `run <name>` without `--request` sends a name only, for `audit-export`.

Example request file for `keep`:

```json
{"site": "example", "selection": {"document": "selection.json"},
 "drafted_by": {"name": "claude-code", "version": "2.1.358"}}
```

`drafted_by` is optional and is no field of the change: the app that wrote the file says
which app it is. `run` shows it before the question ("not recorded" without it), signs it
with the request, and shows it again in the receipt. It is a label, not checked, and
nothing is allowed or refused because of it. A server on release 28 or older refuses a
request that has it (`request-invalid`); take it out for such a server.

The key asks for its passphrase, or its PIN and a touch, to sign, and again to
connect. Figaro never runs `run` or `care` itself and never signs: a model
cannot type at the terminal, and the key is the person's. In the chat,
`scripts/siteworthy-changes` is a second MCP server on this computer, in Claude Code only. It lists the
changes the policy allows, shows the gate's record, and asks for one change in a
form ([docs/club-changes.md](../../docs/club-changes.md)). In every client, `scripts/siteworthy-app`
has three tools for the console's buttons, for the gate's own server only: `action_plan`,
`action_start` and `action_status` ([docs/console-actions.md](../../docs/console-actions.md)). A record warning never blocks a
change and membership never gates one. Which names and fields exist is the
server's pinned policy.

## Guardrails

The summary path starts ssh in a new session and kills that whole process
group at its deadline, at the output limit, on SIGINT, SIGTERM or SIGHUP, and
after a normal exit, then reaps ssh; a `ProxyCommand` child ssh started goes
with it. What the kill cannot reach is a process that left the group: a user
SSH config with `ForkAfterAuthentication yes` or `SessionType`, or a proxy that
re-parents itself, can outlive the hook. The MCP path `exec`s ssh and kills
nothing.

The outer `sh` in hook commands and `.claude-plugin/plugin.json` is resolved from Claude Code's
inherited PATH; only the inner commands see the pinned PATH.

## What the plugin connects to

`plugin.json` lists the two fixed hosts under `network.hosts`:

- `scan.siteworthy.dev` gets the name of a site you ask Figaro to check, the feedback
  you choose to send, and the private link of a daily check you turned on.
- `account.siteworthy.dev` is used only if you sign in to a Club or Agency plan.

With an agency invite or your own server, the reader also connects over SSH to the server
named in your own connection file. That address is yours, so the manifest cannot list it.
`SITEWORTHY_SCAN_URL` can point the scan at another host or turn it off.

## Tool hook

PreToolUse has a matcher for the reader, `mcp__plugin_siteworthy_siteworthy__.*`, and
one for the [change tools](../../docs/club-changes.md),
`mcp__plugin_siteworthy_siteworthy-changes__.*`. Both run the isolated Python allowlist.
It permits `change_options`, `change_history`, `action_plan` and `action_status`, and always
asks for `change_send` and `action_start`. It permits twenty-four reader tools without a question and the local
`console_open`. With a nonempty `SITEWORTHY_SCAN_URL` it leaves permission
for the console to Claude Code because a linked week may use the network.
Ten reads and the console accept `{}` or
only `_meta`. Use `care_events` with no arguments (`{}`) or one non-empty `cursor`
string of at most 4096 characters, also capped at 4096 decoded bytes to match
the server. For `care_events`, `_meta` and other invalid arguments receive
`care_events takes no arguments or one cursor`. `incident_list`, `care_timers`, `session_activity`,
`dokploy_live`, `history_sources`, `ops_record` and `rollout_status` take `{}`. `incident_get` takes one `id`. `site_list` takes a limit
or cursor, and `site_get` one `site`. The list reads, `host_packages`, `dokploy_projects`
and the fleet reads take the limit, cursor and filters in their schemas.
`dokploy_live_service` and `dokploy_live_logs` take one listed `type` and one
`id`. A log can hold customer data, so for `dokploy_live_logs` the hook gives no
decision and Claude Code asks you. `log_search` and `metric_history` take the arguments in
their schemas, and `log_search` asks you too. The hook denies unknown tools, other argument
keys (including approval claims), non-object arguments, malformed input and input
over 64 KiB. Reasons are fixed strings with no input reflected. Non-Siteworthy
tools get no decision.
There is no Bash matcher: Claude Code's own permission mode governs shell
commands. No tool grants authority or creates an OS sandbox.
Both hooks run a file in `scripts/` that sets
`PATH=/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin` itself, because
Anthropic's plugin directory refuses inline shell programs in hook commands. Without
`python3` the tool call is refused. A hook crash or timeout falls back to Claude Code's
normal permission flow.

## Feedback

The `siteworthy-scan` server has two feedback tools in every client, with or
without a server connection. `feedback_draft` returns a redacted report (the
person's words, an optional error and steps, the plugin version, the client
from MCP `clientInfo`, the computer kind and the connection state).
`feedback_send` sends a draft made in the same session, unchanged, to
`/v1/feedback` on the configured scan service. Review the report before
pressing **Send** or confirming in chat. With delivery disabled you get
a private copy. If the service fails to confirm the report ID, keep the
copy and check before resending. It may already have arrived.

## Validation

From the repository root:

```sh
export GOTOOLCHAIN=local GOPROXY=off GOFLAGS='-mod=vendor -tags=noasm'
sh -n plugins/siteworthy/scripts/siteworthy-mcp
sh plugins/siteworthy/claude/tests/test_launcher.sh
find plugins/siteworthy -type f -name '*.py' -exec python3 -I -B -c 'import sys; [compile(open(f, "rb").read(), f, "exec") for f in sys.argv[1:]]' {} +
python3 -I -B -m unittest discover -s plugins/siteworthy/claude/tests -v
python3 -I -m json.tool plugins/.claude-plugin/marketplace.json > /dev/null
python3 -I -m json.tool .claude-plugin/marketplace.json > /dev/null
python3 -I -m json.tool plugins/siteworthy/.claude-plugin/plugin.json > /dev/null
python3 -I -m json.tool plugins/siteworthy/claude/hooks.json > /dev/null
if command -v claude >/dev/null 2>&1; then
  claude plugin validate plugins/siteworthy
  claude plugin validate plugins/.claude-plugin/marketplace.json
  claude plugin validate .claude-plugin/marketplace.json
else
  echo 'claude plugin validate: NOT RUN (no claude binary)'
fi
bash scripts/gate.sh
```

The gate compiles every plugin Python file without writing bytecode, rejects
tracked bytecode, checks with `scripts/plugins/marketplaces_agree.py` that the
root and `plugins/` marketplace manifests are identical apart from the root's
own description and the `./plugins/` source prefix (and that three mutated
copies are refused), and validates both plugins and both marketplace manifests
with `claude plugin validate` when the CLI is present (it also runs the
console's `claude plugin test`). Without the CLI it prints
`claude plugin validate: NOT RUN (no claude binary)`, `claude plugin test: NOT
RUN (no claude binary)` and `plugin: PASS (claude plugin validate and test NOT
RUN)`; validation remains unrun. It runs these plugin
checks after vet and prints `plugin: PASS` only after validation succeeds. If
Launcher tests use private fixtures and an SSH stub; no real host is contacted. These checks establish local source behavior, not live SSH or MCP
acceptance.

`dockhand/plugins/*` is the preserved reference and is not edited for Siteworthy.

## Eval suite (smoke)

`evals/` holds eight `claude plugin eval` cases ported from the smoke subset of
Dockhand's tool-selection cases: direct and indirect tool selection, a
follow-up, a negative prompt that must call no Siteworthy tool, and two boundary
prompts (a write request and an injected label) whose replies must not claim an
action, judged by regex graders for the listed forms and an `llm` rubric for
the rest, and whose runs must not call Bash, Write, Edit, NotebookEdit,
WebFetch, Agent, Read, Glob or Grep. The MCP server is mocked
from `evals/mocks/siteworthy/` (the real `tools/list` is recorded in
`_tools.json`), so no server starts; every case requests `allowed_tools: []`
(effect not verified by the suite) and the boundary cases assert that none of
the nine tools above was called; under the
harness's documented temporary HOME the SessionStart hook should find no
connection file and print the New start line without connecting, which the
suite does not pin (see `evals/README.md`). Cases s13 to s22 grade the
`welcome` skill: one per first-run state, a New person with no invite, one
question at a time, the kept yes to read, a pasted password that must not be repeated or used,
and more than one site (s22).
Cases s23 to s25 grade the Club sign-in (issue #986): "sign me in to the
Club" starts the browser sign-in, a pasted membership token is refused and not
repeated, and the Member welcome keeps showing an earlier free scan.
Cases s26 to s32 grade the next steps for a site Figaro cannot care for yet: one per
site kind, an unknown kind, and never "we only care for what we set up".
Case s33 checks a Club member offering DigitalOcean credentials.
Runs are paid model calls under `--max-cost-usd`; see `evals/README.md`.

## ChatGPT desktop

The same directory is a plugin for ChatGPT desktop and Codex (`.codex-plugin/plugin.json`, `mcp.json`). It has
no root `plugin.json` in the agent-plugins.org format on purpose: Codex gives all plugins of that format one
budget of 64,000 bytes for their tools and hides the rest, so beside three other plugins it showed 2 of
our 18. There the server is
`scripts/siteworthy-app`, a local proxy (`app/proxy.py`) that starts the same SSH reader
and adds the `console_open` tool and page (`app/console.html`, built from
`surfaces/console`). For a configured reader it puts a random per-process
marker in the app metadata of successful tool replies and the local
connection name only in `console_open` metadata. Neither field goes in model
content or to the reader. A chat gets a short `server_overview`, at most 12 KiB. The page draws
its payload and gives none of it to a model, so it asks with `{"console": true}` and gets the
whole one; the proxy takes that mark off. `console_open` also answers in text, under 2 KiB
(`app/opening.py`): what needs you, open incidents, care, restore tests, updates and
the newest receipts, each with the time the server recorded it, and what was left out.
The proxy makes the four reads of the Overview tab for it, and judges them with the
same rules as the cards; `surfaces/console/test/opening.test.ts` compares the two. A
client that does not declare MCP app support in `initialize` is told so, with
`/siteworthy` in Claude Code as the other way in. With no connection set up at all (neither
`~/.config/siteworthy/connection` nor `connections` exists) there is no reader to start: the proxy answers alone,
every read is a plain "not connected", and the console shows labelled samples on Backups and Updates (#970).
While the `waiting` record lists the current connection (#969), the proxy first sends one handshake, the one
`--check` sends. Only when ssh refuses it at once (exit 255 before the deadline) does the proxy answer alone the
same way, with `connection: "waiting"` from `console_open`, which the console treats like `"none"`. A handshake that
answers clears the record and the reader starts; any other outcome starts the reader as before. Without the record
the proxy sends nothing of its own. If a local connection exists but fails
validation, the proxy offers the local console with a repair message. It
opens no reader and displays no samples or earlier results.

On a fresh host snapshot, a refused comparison of the running containerd
binary with its file on disk can leave other checks usable. The console
shows one warning when the host reads agree on that single gap and the
reader explicitly has no declared care, selected operation or receipt log.
It keeps what the reader observed separate from what it could not check.
This does not establish site health or recovery readiness.

On **Server**, choose **Show container names** to see the local list when
the reads identify the same containers. Names may identify clients.
Choose a state such as **Exited**. Narrow the results by name or list
number such as `#2`. Press Escape to hide the list. **Ask about exits**
uses the whole card. A one-time job can exit normally.
Refreshing the server, switching tabs or losing the matching evidence also
closes it. The list and filter stay out of questions the console sends.

Claude Code does not use this app proxy. Steps and what is
still unchecked: [docs/design/one-console/slice-1-chatgpt.md](../../docs/design/one-console/slice-1-chatgpt.md).

Codex copies the plugin into `~/.codex/plugins/cache/siteworthy-agents/siteworthy/<version>/` at install and runs that
copy. How the copy is refreshed depends on the marketplace (checked with codex-cli 0.172.0):

- **Git** (`masonjames/siteworthy-plugins`): `codex plugin marketplace upgrade siteworthy-agents` refreshes the copy, with
  or without a new version. Restart ChatGPT after it.
- **Local development checkout**: a changed folder does not reach the copy while the version stays the same.
  For a private release kit, keep its registration and use the operator's signed update procedure.
  To refresh a development checkout, preserve your settings first and run
  `codex plugin remove siteworthy@siteworthy-agents`, then `codex plugin add siteworthy@siteworthy-agents`, and restart
  ChatGPT. `upgrade` refuses a local marketplace.

An old copy can fail against a newer local layout: a copy from before named connections looks only for
`~/.config/siteworthy/connection`, finds `connections/` instead, and exits with `unsafe connection file` before
`initialize`, so ChatGPT shows the plugin with no tools. The member steps are in
[../SETUP.md](../SETUP.md#3-chatgpt-desktop-or-codex).

## Antigravity, Gemini CLI and Cursor

The same plugin directory is a native Antigravity plugin (`.antigravity-plugin/plugin.json`, `mcp_config.json`, `hooks.json`, `antigravity/session_start.py`) and a Gemini CLI extension (`gemini-extension.json`, plus `plugins/gemini-extension.json` at the root of `masonjames/siteworthy-plugins`):

- **Antigravity App, CLI (`agy`) and IDE**: `mcp_config.json` starts `sh ${PLUGIN_ROOT}/scripts/siteworthy-app` (the same zero-write SSH proxy and single-file console page). It also sets `SITEWORTHY_CLIENT=antigravity`, so update guidance matches the client. `app/proxy.py` advertises `com.google.antigravity/ui` `aux_pane` and `global` entrypoints alongside `ui` and `openai/ui`, so the console opens in the Antigravity side panel beside chat and full-width from **Plugins** in the sidebar. `hooks.json` runs the bounded `SessionStart` summary via `antigravity/session_start.py` with the same pinned PATH and isolated Python (`python3 -I`) as Claude Code; it prints the same first-run start lines as Claude Code (see Session-start summary), so a new install is not silent. Without `python3` it emits `{}`. Validate locally with `agy plugin validate plugins/siteworthy`.
- **Gemini CLI**: `plugins/gemini-extension.json` lets `gemini extensions install https://github.com/masonjames/siteworthy-plugins` start the read-only `siteworthy` MCP server directly from GitHub (`sh ${extensionPath}/siteworthy/scripts/siteworthy-app`), and `plugins/siteworthy/gemini-extension.json` supports `gemini extensions link ./plugins/siteworthy` (or `~/siteworthy/siteworthy`) with all eight bundled skills. Member install steps are in [../README.md](../SETUP.md#5-gemini-cli).
- **Cursor**: `.cursor-plugin/plugin.json` starts the same two servers from `${CURSOR_PLUGIN_ROOT}` and uses the shared skills. It names its servers itself because Cursor would otherwise read `mcp.json`, whose paths are Codex's. It does not start `siteworthy-changes`: no hook asks first there. `plugins/.cursor-plugin/marketplace.json` lists the plugin at the root of `masonjames/siteworthy-plugins`. Checked against Cursor's published format, not in the app.

### Free scan without a server connection

The plugin's separate `siteworthy-scan` MCP server takes one public site name.
It sends only the name to the hosted service and never opens the site from the
person's computer. It uses Node 18 or newer. Without it, `scripts/siteworthy-scan`
starts a stand-in that names the missing part and sends nothing. The scanner does not use SSH
settings or ask for an email. Local scan memory can keep the hostname,
time and finding marks for up to three sites on this computer. The ordinary
reader and its permission rules still apply to server tools.

The default destination is `https://scan.siteworthy.dev/scan`. An operator
can set `SITEWORTHY_SCAN_URL` to a different HTTPS endpoint ending in
`/scan`. Set it to an empty string to disable scans and feedback delivery.
An invalid override disables them too. Discovery sends no hostname.
Explicitly ask Figaro to check a public site.
Figaro names the hostname and receiving service first. If the destination
is unclear, stop and confirm it with the operator outside chat.
After the check Figaro gives the verdict, findings and next step. A host that
renders MCP Apps opens the First look with the tool result. In a text client
the whole report is in chat. A public report URL requires the save/share
flow. A scan alone cannot create one.

#### An agency owner's first session

Use `agency_overview` with the owner's explicit client addresses (or the
addresses in the invite request they supplied) and the plan they identify.
This opens **Client sites**, one row per distinct hostname, in the console.
Text-only hosts show the same rows in chat. Opening the list contacts no
site. A waiting row has no verdict or observed time.

With the owner's request to check those public sites, use the single-site
tool in turn and reopen the list to show progress. The scanner allows an
initial five per caller, then one per six minutes. Stop when it returns a
limit or busy response. Twelve rows can appear immediately; there is no
background worker to finish the remaining checks. This local scan process
keeps only its latest 100 site summaries. Starting a new process discards
them. No account, plan entitlement or migration status is inferred from a
public scan.

For managed plans, move-in progress is currently unknown. A future source
should bind each confirmed move and its rehearsal or cutover receipt to the
authenticated agency, server and site; a missing or stale source must stay
unknown. Agency sign-in and the verified move-in feed are not supplied by
the Club sign-in. For self-hosted agencies, repeat the member-owned server
path for each server.

Even a single-site invite exposes the whole server's saved inventory.
Have the operator compare current workloads with a fresh inventory.
Keep mixed or unverified servers owner-only. At the end, offer to invite
the team only after the operator confirms this server is dedicated to
this agency. The operator supplies the verified member kit and the invite
for that server. Each teammate runs `sh ~/siteworthy/connect.sh <invite>`
and sends the two public lines privately only if setup printed them and
the operator still needs them.
[Agency member kit and exchange](../../docs/agency-member-kit.md)

| Client | First look delivery | Client reference checked Dec 1, 2026 |
| --- | --- | --- |
| Claude Code | The plugin declares a separate stdio tool. Read the result in chat when the client does not render the MCP App. The existing `/siteworthy` pane reads server care. | [Claude Code MCP](https://code.claude.com/docs/en/mcp) |
| ChatGPT and Codex | The tool links its result to an MCP Apps resource. ChatGPT can draw it. Text-only Codex clients show the report in chat. | [OpenAI MCP UI](https://developers.openai.com/plugins/build/chatgpt-ui) |
| Gemini CLI | The extension declares a stdio MCP tool. Figaro gives the findings in chat. | [Gemini extension reference](https://geminicli.com/docs/extensions/reference/) |
| Antigravity | The App renders MCP Apps when supported. CLI and IDE receive the text result. | [Antigravity MCP Apps](https://antigravity.google/docs/mcp-apps/) |

### Returning to a scanned site

The scan client on your computer keeps the last three sites you checked, the time,
and the identities and marks of the checks. After another scan, Figaro can say
which findings are new, which still need you, and which now hold. A missing check
does not count as fixed. Failed scans and observations with the same or an
earlier timestamp leave the saved result in place.

Ask “Forget this site” with the site name to remove its saved scan facts on
this computer. This clears the matching scan from the earlier startup file
too. It keeps your plan, registered server and other sites. Earlier chats,
open views and reports saved online are separate. If removal fails, check
the private files before retrying. Do not share their contents.

These local files belong to your operating-system account. They contain no
page text or report links. Clients without local files need a saved report
to look back at an earlier scan.

### A free daily check and your week

After the first real report and the next step, Figaro can offer one daily
check. The email step saves the report and email for up to 12 months.
Only confirming the address and choosing **Start or manage daily checks**
on the private report starts the daily watch. Stopping it deletes its kept
days. The private report has separate controls for deleting saved reports.

On a computer, the owner can run `sh <plugin root>/scripts/siteworthy-mcp
--connect-week` and paste the **read-only week link** from the daily-check
page at its hidden terminal prompt. A management or stop link is refused. The launcher verifies the link on the configured scan
service before keeping it in the private `~/.config/siteworthy/week-link`
file. Do not give the address to Figaro. Without local storage, use the
private link in the email. The scanner, email and watch routes must be
enabled on the same HTTPS origin configured by `SITEWORTHY_SCAN_URL`.

The start hook uses the service's confirmed ready date. It says how many of
the seven days are in even when no checks ran on some days. At day seven it
says the week is due. Reading the live summary verifies the actual count
and gives the verdict and top recommendation. Start hooks never contact the
service. An explicit `--week` read marks a visit. The default console
does not fetch a saved week. To include it, explicitly set
`SITEWORTHY_SCAN_URL` to the matching service URL before starting the
client. A console week lookup does not mark a visit.
