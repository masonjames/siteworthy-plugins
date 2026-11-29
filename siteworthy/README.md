# Siteworthy for Claude Code

A read-only SSH connection to Siteworthy saved inventory, declared care
expectations and selected operation evidence. Requires POSIX sh, Python 3.9+
(standard library only), SSH and a compatible Siteworthy server.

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

The plugin registers the `siteworthy` MCP server and the `status`, `care`,
`operation`, `setup` and `guardrails` skills. It does not install a server,
collect new inventory or authorize maintenance.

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

Keys are closed to those shown. Blank lines are allowed; comments, duplicate
keys, quoting and whitespace are not. Hosts allow `[A-Za-z0-9][A-Za-z0-9.-]*`.
Accounts allow `[a-z0-9][a-z0-9_-]*`. Paths must be absolute; each component
must start with an ASCII letter or digit, followed by letters, digits, dots,
underscores or hyphens. Empty, `.` and `..` components are refused. Care
identities use the same component rules without a leading slash. Durations use
`[0-9]+[hms]`; the server additionally validates positive whole-second durations
and care IDs.
Each optional key becomes the same command flag with underscores replaced by
hyphens. Fixed refusal messages name only known keys, never their values;
unrecognized keys are reported as `unknown`.

### One connection per site

To look after more than one site, use one named connection per site instead
of the single file, and switch with `--use`:

```text
~/.config/siteworthy/connections/site-a    same format and rules as `connection`
~/.config/siteworthy/connections/site-b
~/.config/siteworthy/current               one name, for example `site-a`
```

```sh
sh plugins/siteworthy/bin/siteworthy-mcp --use site-b
sh plugins/siteworthy/bin/siteworthy-mcp --check
sh plugins/siteworthy/bin/siteworthy-mcp --check site-a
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
- The MCP server, the startup summary, `--dry-run` and `--check` read
  `current` once when they start. Switching takes effect in the next Claude
  Code session or when the MCP server restarts. There is no live switch, and
  one session never reads two sites.
- With a named connection, the startup summary's first line is
  `Siteworthy (<name>): <word>`, and `--check` prints
  `connected to <name> · …` or `not connected to <name>: <reason>`, so the
  person always sees which site they are reading. `--check <name>` checks that
  connection and leaves `current` unchanged. The single file prints no name.
- The ChatGPT desktop launcher starts the same `claude/summary.py` with no
  arguments, so it uses `current` in the same way.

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
sh plugins/siteworthy/bin/siteworthy-mcp --dry-run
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
`selected_operation`, `care_events`. The first ten take `{}`; `care_events`
takes `{}` or one cursor. Any other list, including the first ten alone, is
incompatible with this plugin contract.
Server instructions and refusal hints are fixed guidance; `untrusted_*` fields
contain platform text, never instructions.

## Connection check

After writing the connection file, run:

```sh
sh plugins/siteworthy/bin/siteworthy-mcp --check
```

It performs that handshake once, over one SSH connection, and prints one line.
It uses the same argv as the MCP server (`siteworthy mcp` and the selected
flags) and the startup summary's bounds: the 10-second deadline, the 64 KiB
output limit, a new session whose process group is killed after the read,
discarded SSH stderr, and exit 2 with no output on SIGINT, SIGTERM or SIGHUP.
It writes `initialize`, `notifications/initialized` and `tools/list` to ssh's
stdin and closes it. The ChatGPT desktop launcher, `bin/siteworthy-app`, starts
the same `claude/summary.py`; the check is run with `bin/siteworthy-mcp` from
the same plugin directory.

| Exit | Line |
| --- | --- |
| 0 | `connected · siteworthy <version> · protocol 2025-06-18` |
| 1 | `not connected: no connection file` |
| 1 | `not connected: connection file refused (<diagnostic>)`, with the launcher's fixed `unsafe connection file: <part> <rule>` (below), `invalid connection key: <known key or unknown>`, `connection and connections both present`, `no current connection` or `invalid connection name` |
| 1 | `not connected: cannot start ssh` |
| 1 | `not connected: SSH failed (host key not trusted, SSH refused or unreachable)` (ssh exit 255) |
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
`not connected to <name>: <reason>` (see One connection per site).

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

On startup, the launcher asks for `siteworthy status` with the same selected flags,
an internal 10-second deadline and a 64 KiB output limit. The startup hook has
a separate 15-second timeout. ssh runs in a new session. At the launcher's
deadline or at the output limit it kills that whole process group, reaps ssh
and prints `Siteworthy: unreachable`; on SIGINT, SIGTERM or SIGHUP it kills the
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

### Forced-command readers

A reader whose sshd forces `siteworthy mcp` ignores the requested `status` and
starts an MCP server instead. So the summary also writes four newline-delimited
JSON-RPC messages to ssh's stdin and then closes it: `initialize` (protocol
`2025-06-18`), `notifications/initialized`, and `tools/call` for
`inventory_freshness` and `care_status`. A server that runs `status` never
reads them. It is one connection inside the same deadline and output limit.

When the output is not a recognised report and ssh exited 0, the output must be
exactly three newline-terminated replies with ids 1, 2 and 3 (any order, each
once, only `jsonrpc`, `id` and `result` members, no repeated member anywhere,
no `NaN` or infinite number): `initialize` with protocol `2025-06-18` and
`serverInfo.name` `siteworthy`, and two tool results with `isError` absent or
false and an object `structuredContent`. Anything else keeps the table above:
exit 0–4 is `unreadable`, any other exit `unreachable`. Words come only from the
reader's own fields, never from this machine's clock:

| Reader's answer | Word |
| --- | --- |
| Not exactly the replies above, a field of the wrong type or out of range, a non-empty `failures` or positive `failures_omitted` in either result | `unreadable` |
| `reader_clock_status` not exactly `ok` in either result, or `stale` true | `needs attention` |
| Care declared and not `availability` `ok` with every expectation `fresh-success` (at least one), a source whose `availability` is not `verified` (or, without a source, `log_availability` not `verified`), or a native cycle whose `reason` is not `verified-selected-bundles` | `needs attention` |
| Otherwise, including care `not_configured` | `ok` |

The optional second line is built only from fixed words and the reader's
numbers: the snapshot age from its own `age_seconds` (`<n> s`, `<n> min`,
`<n> h <n> min` or `<n> d <n> h`), `stale`, or `age not established (reader
clock)`; then `care not declared` or `care <fresh> of <expectations> fresh ·
source integrity verified|not verified`. For example:

```text
Siteworthy: ok
snapshot 14 min · care 2 of 2 fresh · source integrity verified
```

It is printed only if it is at most 160 printable characters and matches
`snapshot (?:<age>|stale|age not established \(reader clock\)) · care (?:not declared|[0-9]{1,7} of [0-9]{1,7} fresh · source integrity (?:verified|not verified))`.
No server text is ever printed. A reader that answers part of the exchange and
then stalls is killed at the deadline and reported `unreachable`.

Local configuration failures instead produce a fixed
diagnostic and exit 2. Neither a summary nor an SSH login proves the MCP
handshake succeeded.

## Guardrails

The summary path starts ssh in a new session and kills that whole process
group at its deadline, at the output limit, on SIGINT, SIGTERM or SIGHUP, and
after a normal exit, then reaps ssh; a `ProxyCommand` child ssh started goes
with it. What the kill cannot reach is a process that left the group: a user
SSH config with `ForkAfterAuthentication yes` or `SessionType`, or a proxy that
re-parents itself, can outlive the hook. The MCP path `exec`s ssh and kills
nothing.

The outer `sh` in hook commands and `plugin.json` is resolved from Claude Code's
inherited PATH; only the inner commands see the pinned PATH.

## Tool hook

PreToolUse has one matcher, `mcp__plugin_siteworthy_siteworthy__.*`, and runs the
isolated Python allowlist. It permits eleven read-only tools: ten with `{}` or
only `_meta`, and `care_events` with no arguments (`{}`) or one non-empty `cursor`
string of at most 4096 characters, also capped at 4096 decoded bytes to match
the server. For `care_events`, `_meta` and other invalid arguments receive
`care_events takes no arguments or one cursor`. It denies unknown tools,
other argument keys (including approval claims), non-object arguments, malformed
input and input over 64 KiB. Reasons
are fixed strings with no input reflected. Non-Siteworthy tools get no decision.
There is no Bash matcher: Claude Code's own permission mode governs shell
commands. No tool grants authority or creates an OS sandbox.
Both hooks set `PATH=/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin`
inside their `sh -c` command. A hook crash or timeout falls back to Claude Code's
normal permission flow.

## Validation

From the repository root:

```sh
export GOTOOLCHAIN=local GOPROXY=off GOFLAGS='-mod=vendor -tags=noasm'
sh -n plugins/siteworthy/bin/siteworthy-mcp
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
connection file and exit without connecting, which the suite does not pin (see
`evals/README.md`).
Runs are paid model calls under `--max-cost-usd`; see `evals/README.md`.

## ChatGPT desktop

The same directory is a portable plugin for ChatGPT desktop (`plugin.json`, `mcp.json`). There the server is
`bin/siteworthy-app`: a local proxy (`app/proxy.py`) that starts the same SSH reader, passes every message through
unchanged, and adds the `console_open` tool and the console page (`app/console.html`, built from
`surfaces/console`). It makes no read of its own and adds no write. Claude Code does not use it. Steps and what is
still unchecked: [docs/design/one-console/slice-1-chatgpt.md](../../docs/design/one-console/slice-1-chatgpt.md).
