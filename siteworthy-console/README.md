# Siteworthy care console (Claude Code)

`/siteworthy` toggles a read-only pane drawn from the `siteworthy` plugin's
server: how old the saved snapshot is and whether it can be trusted, the
declared care expectations with one closed word each, what the operator
selected at startup and how it stands, and the selected care evidence as the
server verified it. Native cycle bundles are labeled as native cycles, with
their independently verified request pin, checker key and receipt references;
they are never presented as legacy receipt-log history. The care view includes
the verification reason, coverage limit and next action. The operation header
counts declared care outcomes as well as source verification: a verified
signature cannot turn failed, stale or inconclusive care into an ok operation.
Its next action is also shown in the operation and receipt views. Unavailable
reads display no source references, even if a malformed reply carries old
references. A failed or malformed source read clears the previous care and
operation result; a later refusal cannot leave an older pass on screen. Local
read limits retain the last snapshot with a read-limit notice because no new
read occurred. Command replies retain the cached summary. A prior actual read
error remains alongside the limit notice until a successful read clears it;
discarded evidence never returns on a throttled retry. `/siteworthy care`,
`/siteworthy operation` and `/siteworthy receipts` open on that view; bare
`/siteworthy` closes from any view. In the terminal pane: `o` overview, `c` care, `p`
operation, `e` receipts, `r` refresh (or retry), `v` details / caveats, `g` the
glyph legend, `q` close, `1`–`9` select a row and show its detail. The desktop
pane is the tabs and their cards: it keeps `r` and `q` and offers none of the
other keys (below). A status
line (`Siteworthy snapshot freshness ○ ok · snapshot 3 h 12 min`) is set from
one `inventory_freshness` read at session start, before any pane opens, and
from the pane's overview reads after that. Session status, including reconnect
status, explicitly labels snapshot freshness rather than overall care health.
The snapshot indicator describes only inventory freshness; the overview
aggregate also counts the independent overview envelope. A pane opened while
that first read is still retrying lets it go: the read makes no further call
and writes nothing, and the status line is next written by an overview read in
the pane (a pane opened on another view leaves it until one).

On a computer with no server set up, or with access not confirmed yet, the
plugin's server offers only `console_open`. The console then asks that tool
for the connection state alone, which opens nothing and never uses the network.
A `siteworthy` plugin older than 0.29.0 refuses that question, so the console
then asks with no arguments. The pane and the status line say it in plain words
with a next step, and offer `r` to check again and `q` to close. When a read
fails, the pane shows the plugin's own sentence about the cause.

When only the containerd comparison was refused, a fresh inventory read
still reports the check that was not read. The terminal overview shows **Partial
snapshot** with the age, observation time and remaining host facts when
both current reads agree. Expand the audit details to see the failure on
each read. A partial snapshot gives no assurance about the running service
or backup and recovery checks.

The snapshot does not say why the comparison was refused. Give the host
operator the observation time. If the collector’s local summary for that
collection is available, it may include a refusal reason. Keep the logs
private and leave the collector’s protections on.

The pane is a [Claude Code mod](https://code.claude.com/docs/en/plugins/mods/overview#turn-mods-on-or-off).
Use the engine version in the fixture lock or a newer one (see below).
Start a new local `claude` session with both plugins enabled and type
`/siteworthy`. Mods are enabled by default on supported versions. If the
pane is missing, check `/plugin` and any managed settings that restrict
mods. The connected `siteworthy` plugin provides eleven read-only tools
independently of the pane. The console uses five of them.

Install: `claude plugin install siteworthy-console@siteworthy-claude --scope user`
after adding this repository's `plugins/` folder as a marketplace. Check:
`claude plugin validate plugins/siteworthy-console` and
`claude plugin test plugins/siteworthy-console`. TypeScript checking is a
separate gate (`tsc` against the engine's declarations); the tests passing does
not establish a passing typecheck. The engine writes its declarations as one file
(the plugin-authoring skill's `types/claude-code.d.ts`, named in its header); a
`tsconfig.json` kept outside this folder, with the compiler options that header gives
and `include` naming that file and this folder's `hooks`, `types` and `tests`, runs it
with `tsc -p <that file>` (TypeScript 5.4 or newer; the console's own `node_modules`
has one).

## What the words mean

Every state is drawn as a mark and a word (`○ ok`, `◐ attention`, `● failed`,
`◌ stale`, `◌ missing`, `◌ inconclusive`, `◌ unverifiable`, `◐ verifying`,
`◐ uncertain`, `· not selected`, `◌ unknown`), so a line reads in monochrome
and to a screen reader. The marks are the load-line's text twins, the same four
the cards draw and the skills lead a verdict with: `○` holding, `◐` needs you,
`●` failing, `◌` not known. `symbols` in the plugin's settings picks `unicode`
(default), `ascii` (`+ ok`, `! attention`, `x failed`, `o stale`, …) or `words`
(`[ok]`, the word alone). The legend (`g`) explains each.

The rules the drawing keeps, in every view:

- A read whose availability is not `ok` is only ever drawn as that word
  (`◌ unverifiable`, `◌ missing`); it never becomes `ok` by being empty, and an
  empty list after a read that did not verify is never "nothing to do".
- Three stalenesses stay apart: the snapshot (older than 24 h or from the
  future), the reader's own clock (`regressed`, which demotes every
  age-dependent word to `uncertain`/`inconclusive`; the server drops the ages
  and the console withholds, by member name, the ages and completion times it
  still sees: in the care detail, `age_seconds`, `observed_completed_at` and
  the header's `evaluated_at`; in the operation detail, a member whose name
  ends in `_at` or has an underscore-separated part equal to `age`, `seconds`,
  `expires`, `expiry` or `expired`, a name heuristic that a time-valued member
  named otherwise passes), and a care expectation's age against its declared
  window. A regressed clock on either of the overview's
  two reads makes an otherwise ok header `uncertain` (a stale or failed word
  stands), and every header shows its time only under a clock the read calls
  ok.
- Ages are the server's (seconds in the payload), never this clock's; clock
  times are shown in this machine's zone with its name (`Nov 29, 2026, 7:31 PM
  EST`), or in UTC when the zone cannot be told. The operation view's raw
  `*_at` members stay in UTC.
- Every string that came from a payload, whatever its member name, is shown
  through one sanitiser: every control and format character (the Unicode `Cc`
  and `Cf` classes: the bidi controls, the zero-widths and joiners, the soft
  hyphen, the tag characters, the interlinear marks), the line and paragraph
  separators, the Hangul fillers, the combining grapheme joiner and the
  variation selectors are removed, runs of space collapsed, the result bounded.
  A number is drawn only when it is one. A clock time is drawn only from an RFC
  3339 string, so a local-time parse is never labelled UTC. Nothing from a
  payload is acted on, and a server's own refusal text is shown the same way.
  Width is counted in code points everywhere (a surrogate pair is never
  split, in a cut or a wrap), not in display cells, so wide characters in
  platform text can still overflow a column; that is a known limit.
- For selections other than plugin updates, `availability: available` only says
  the summary was read; its standing is the server's own exit predicate
  (`status_attention.go`) applied
  literal by literal: a recovery is ok only when available, its saved state
  `verified`, its overall outcome `pass` (and a WordPress reference's check
  available and passed); a plan only when available, not consumed pending
  reconciliation, not incomplete after application and, when bound to a journey
  and applied, observed to pass; a case only when its status is known and
  nothing is unresolved; transactions only when observed, not stale and
  `completed`; an advisory only when known and not requiring action; a coverage
  report only when `complete`; a receipt log only when `verified`. A `fail`
  outcome is failed; anything else short of ok is attention (or stale or
  inconclusive by its own word). The one header mark above the rows is `ok`
  only when every selection and the selected log are and the read's envelope
  carries no collection failure; the care and overview headers count their own
  envelopes' collection failures the same way, as failed. A failed check of one
  named part (Docker, Dokploy, packages, automatic updates, the private network
  or a system check) is different: it is listed and counted as `check not read`,
  and only the answers that rest on that part are not known. The receipts view draws the log of the `selected_operation`
  read and never a log an earlier read carried. The operation header does not
  stand in for the server's exit code: care expectations and snapshot
  staleness have their own views.
- Plugin-update standing is the console's own stricter rule, with no
  plugin-update exit predicate in `status_attention.go`. The server emits null or
  the unchanged `ReadContext` projection (`internal/mcp/server.go:434–457`); the
  status/approval/reason producers are `internal/pluginupdate/operation.go:147–148`
  and `store.go:215–229`, with outcomes in `check.go:16–20` and reconciliation in
  `engine.go:50–53`. Only a consumed, retained verified result with the passing
  reason reads ok.
- Inconclusive never means pass.

## What it reads, and how often

Five of the server's tools, each with no arguments: `inventory_freshness`,
`server_overview`, `care_status`, `selected_operation` and, for the desktop cards
only, `container_list`. `care_events` is not read: no card uses it. `host_packages`
is not read either: the package facts the cards show come from the server overview's
`package_summary` (below). Nothing here approves, applies or writes server evidence;
the console's own `tool.check` admits only those five with an empty argument object (an MCP `_meta` member is tolerated and
stripped) and denies anything else from this plugin, while a foreign decision
passes through unchanged (a deny stays a deny, an ask stays an ask); a check
that arrives with no origin at all is treated as foreign and passed through. A payload is kept only after the drawings it will appear in have
run on it, so a shape the server did not promise is an error line, never a
crash while drawing.

Polling runs only while the pane is open and has the keyboard: every 2 minutes,
doubling to a ceiling of 10 minutes on errors and resetting on success, never
more than 36 loads' worth of reads an hour (the pane says when reading resumes), and
`care_status`, `server_overview` and `selected_operation` each at most once a
minute, including when no care is declared (each can re-verify selected evidence).
Operation and Receipts reuse their shared selected-operation cache inside that
window; switching views does not trigger another call. Opening a view right after
the read it would make shows that read with no notice; asking to read again inside
the window shows the throttle notice, since that person is waiting on a read.
Overview still reads inventory freshness independently: its status line describes
that read only, while retained overview data keeps its own snapshot timestamp and
the banner explains that each cached mark is as old as its own read. A read of a tool already in flight joins it rather than making a
second call, but only when both began in the same open (a pane never joins the
status-line read made at session start, and a reopen joins none of the closed
pane's reads); the budget and the spacing are reserved before a call is made and
checked again on every retry, and the console's own throttling never counts as
an error for the backoff. Every timestamp comes from the engine's clock. A client attaching (a reconnect, a second surface) starts a new read generation,
clears cached evidence and capability refusals, and reads the open view again.
The status line says "not read since reconnect" until an inventory-freshness read
follows, including when the pane is closed; attaching adds no status-only read.
The session-start status line ends in "/siteworthy opens the console" while no
pane is open, because a client's command menu may list the plugin's skills
(`/siteworthy:care` and the rest) before this command (Mason, November 28).
Late replies from the previous connection cannot restore an old site or hide a
new capability. The hourly budget and care spacing still apply: an attach inside
that spacing leaves the view empty with its limit notice, not an old success. The
engine supplies no separate site-switch notification; these guarantees cover a
server/site change observed through attach, not an undetectable server replacement.
The keyboard returning after more than 30 s reads again. A reconnect
of the MCP server itself is not an event the engine raises to a mod, so it is
noticed on the next read. Toasts are raised on every transition of the care word, the snapshot's word
or the reader clock status, in either direction, while the pane is open; a
degradation right after a recovery is never swallowed. Closing the pane
forgets the words last seen, so the first read after a reopen announces
nothing: what changed while the pane was closed is on screen, not in a toast.
A flapping source can therefore toast on every read (an overview read
carries two keys, the snapshot's word and the clock status, so up to two),
which the read bounds above cap. A read still in flight when the pane closes
belongs to that open: its result is dropped when it returns, a retry still
waiting makes no further call, a refusal it brings back is not held against
the next open, and a reopen starts its own read rather than joining one the
closed pane began. A call the engine sent completes at the server and counts
against the budget. A call the engine refuses as not connected (no connected
MCP tool) was never sent: before the retry it gives back its budget entry, and
the care spacing only if that is still its own.

## The server contract

`capabilities.lock.json` and its executable copy, `hooks/lock.ts`, bind:

- The declared engine release to the version string the fixtures stub:
  **2.1.309**, the oldest engine the console runs on. This source check does not
  prove which CLI version ran the tests. The earlier informational **2.1.308**
  entry granted no compatibility.
- The console package name and version to `.claude-plugin/plugin.json`.
- The source repository and SHA-256 identities of the manifest, hook configuration,
  register module, the generated console core (`hooks/core.ts`), public types, README,
  both fixture test files, the conformance test and its generated scenarios
  (`tests/scenarios.ts`). Each hash is
  over the file's exact bytes. The lock copies are excluded to avoid a circular hash;
  the Go check requires the executable copy to contain only the identical JSON literal.
- The server name, protocol revision, eleven tool names and description digest to the
  Go server source. `READS` is the five-tool subset drawn by the console.
- The closed capability set: `console.read`, `context.select` and
  `prompt.submit.context`. All remain read-only and convey no approval authority.

From the repository root, `go test -count=1 ./internal/mcp/...` runs
`TestConsoleCapabilitiesLock`, including `manifest_precedence`, `extra_file`,
`native_acceptance_refuses` and `engine_fixture_binding`. It checks every
identity above. A manifest `hooks` key is refused, even after re-pinning its
hash. Other manifest and hook-configuration keys have no allowlist; their exact bytes
are hash-pinned. The check walks the plugin directory and refuses files outside the pinned set
and the two lock copies. Source edits require re-hashing the named files in the JSON lock and copying
that JSON into `hooks/lock.ts`; changing a version field alone is not evidence of
compatibility. Run plugin validation, the engine-kit tests and the separate typecheck
again on that exact source before treating a revised lock as fixture-tested.

At runtime the module requires the declared and fixture engine identities to agree,
and `session.version().version` to be that version or newer (owner's decision,
November 12, 2026; it was an exact match before). A version is three dot-separated
whole numbers of at most six digits with no leading zero, compared part by part:
`2.1.309`, `2.1.321`, `2.2.0` and `3.0.0` pass; `2.1.308`, `2.0.999`, a missing or
empty version, `2.1`, `2.1.x`, `v2.1.309`, `2.1.309-beta`, `02.1.309`, `2.1.0309` and
`1000000.0.0` refuse console reads and attachment with an explicit notice. The engine
spells a development build as its release and a build stamp (its declarations'
`SessionVersion`: `2.1.280-dev.20260920.t101500.sha1a2b3c4`); such a version counts as
its release, and any other suffix is refused. A newer
engine is trusted to keep the hooks this console uses; nothing checks that it does. A changed or unknown
capability set also refuses the console; it cannot silently drop to a smaller feature
set. Before session start, the console reports "not started". According to the engine's
documented behavior, disabled or absent hooks leave the module unloaded. The fallback
is the separate `siteworthy` plugin's
read-only tool surface ([manifest](../siteworthy/.claude-plugin/plugin.json), lines 4–9;
[tool allowlist](../siteworthy/claude/pretooluse_allowlist.py), lines 7–12 and 42–52).
This PR does not test that hooks-disabled fallback or the loader's behavior.

Effective engine capability introspection is **unavailable**. The local engine API
reference was searched at `CoreEngineInterface`, `SessionVersion`,
`PluginRegisterInput` and `PluginRegisterUses`: it exposes the engine version,
plugin name/root and scanned hook/call uses, but no effective-capability query or
MCP tool listing. The lock records both limits. The runtime does not manufacture
an introspection result from a manifest or version. Instead, a server refusal for
`care_status` or `selected_operation` explicitly withholds its dependent views and
names the refused tool. Other reads and changed payload shapes display their own
refusal. No tool-list or raw operator call is used to work around that limit.

`fixture.surfaces` records engine-kit coverage of terminal and desktop element
contracts only. `native_acceptance` is false for both. These fields do not qualify
an actual terminal, desktop client, installed package or host, and the tests do not
exercise the clients' paint or prove the engine's hooks-disabled loader behavior.

## The desktop tabs: cards from the console core

On the desktop surface the Overview view is the console core's six built tabs,
Overview, Care, Changes, Recovery, Server and Receipts, each drawn as cards from the same page model the
HTML console draws (`surfaces/console`, `pageFor(tab, reads)`): a row of tabs, the
model's scope line (the site the reads name, by the administrator's `site_label` when the
server overview carries one for it, the server, the reader's build and the
snapshot's age, each "not known" when the reads do not establish it), the
headline, then each card in the model's order with its load-line mark (the core's
drawing, as an `Svg` in a fixed mid tone since an image cannot follow the theme, named
for a reader who cannot see it), its badge (coloured by the model's
tone), figure and caption, rows, note, time and actions. One drawing function
(`pageCards`) draws every tab. A stale, not-known or unbuilt card has a dimmed frame
and values; a card still reading shows placeholders and no values. Under the cards
is the page's one sentence on what it does not show, and, where the page keeps rows
back as proof (ids, hashes, the reader's own reason words), a "Show proof" button
that draws them on every tab until it is pressed again or the pane closes. The pane decides
no word, state or tone: `hooks/core.ts` is every file of the core but its judgement
(`model.ts`, `shared.ts`, the page sources and `pages.ts`), generated by
`surfaces/console/sync.ts` (a mod is installed by copying its own folder, so it cannot
import the core). The terminal keeps its rows and has no tabs. The keyboard views (care,
operation, receipts, selected context, pending plan), the details and the legend are
the terminal's since November 27, 2026: the desktop pane draws no button for them
under its cards, only refresh and close. A desktop pane opened on one of those views
by its command (`/siteworthy care`) still draws its rows, with one way back,
"back to the console".

The tab row follows the model's `TABS` and draws only the built ones: the tab in view
is the primary button (pressing it changes nothing) and the others are secondary
buttons, so the row reads as tabs with the current one filled. Sites is left out until built. The tab shown is session state (`tab`, kept under the shape tag
`built-tab-v1`, beside `view` and `row`): it survives a reload, and a kept value that
is not a built tab (a tab not in this version, an older value, another tag) is the
Overview. Building Receipts (November 13, 2026) kept the tag: the stored value is still
one tab id, an earlier console could never have kept "receipts", and an earlier console
reading "receipts" kept by this one shows the Overview, as for any tab it does not build.

The cards need what the core names for the tab in view (`TAB_READS`): the Overview
reads all four of its reads, Care `inventory_freshness`, `care_status` and `server_overview`, Recovery
`inventory_freshness`, `care_status` and `selected_operation`, Changes
`inventory_freshness`, `selected_operation` and `server_overview`, and Server
`inventory_freshness`, `server_overview` and `container_list`, and Receipts
`inventory_freshness` and `selected_operation`. Once a desktop has drawn
the pane in an open, an overview load reads what the tab in view needs, and only
that: `server_overview` on the Overview, Care, Changes and Server. Recovery and Receipts skip it. A pane drawn only on the terminal makes
the overview's two reads, whatever tab was kept; closing the pane, session start and
a reconnect forget which surfaces drew it. The first desktop drawing of an open
starts the tab's reads beyond the overview view's own, once, even when the pane does
not have the keyboard (the open's own first load, made before the pane knows its
surface, reads the terminal's two). Values read for one tab are kept when another is
shown: choosing a tab reads only what it needs, does not hold current (read within
six minutes with no failure since) and did not call in the last minute whatever came
back, through the same reads as every load. So a switch right after a read makes no
read and shows no read-limit notice, and a run of switches while a read keeps failing
calls it at most once a minute and never spends the hourly budget ("Read again" and
the poll are not held back this way). `container_list` is accepted on its shape alone
(the core's own check of the members its card reads; no text is drawn from it at
acceptance). A selected-site reply (one carrying `evidence_scope`) is refused for every
read as before, so the Containers card's selected-site wording is not reached here.
Each card read is kept as it lands, and a load does not wait for them. A server that
does not offer `care_status`, `selected_operation` or `container_list` (its refusal
names an unknown tool) is not called again until a reconnect; the pane says the server
does not advertise it, and the cards that rest on it read "Not known: this server does
not offer …". A refusal of `server_overview` naming an unknown tool is an ordinary
failed read: every server offers it. The engine's own words before a refused call's
reason ("HooksError: siteworthy-console: $.mcp.call: ") are taken off; the reason
itself is shown as it came.

**The Receipts tab (November 13, 2026)** lists the newest receipts of the selected
log from `selected_operation`'s `receipt_entries` (PR #505): when, what, result, site
and the first 12 characters of each receipt id (the card's ask carries the full ids),
newest first, and "and N older not listed" for the rest; with older ones left out the
caption and headline speak for the newest only ("The newest 32 receipts recorded a pass;
8 older not listed"). A failed outcome is failed, never neutral; a receipt with no
recorded outcome says so and is not green, and a pass is green only for a producer kind
the reader names. A list or reason that disagrees with the receipt log, care source or
care declaration beside it is not known. When the
reader lists nothing (`available` false) the card is not known with a plain sentence
per reason, never empty or zero; an empty log is the empty state and not an all-clear.
A reader older than PR #505, a null member and a member in a shape the core does not
know (counts that do not add up, sequences out of order, more than 32 entries, odd
times or huge strings) are not known too. Its Receipt log card is the Overview's
Receipts card, never green unless the receipts are listed. The older text receipts
view (`/siteworthy receipts`) is unchanged.

**The package facts are the server overview's summary (November 13, 2026).** On a real
host `host_packages` is about 800 KB, more than the engine hands a mod, so the console
never calls it. The Overview's update rows and its Needs item, Changes' Server changes
and Scheduled cards and Server's Packages, Release and Private network cards read
`server_overview`: its `package_summary` (counts, freshness and known flags, bounded
held and phased lists with their omitted counts, the running kernel), `updater_policy`,
`updater_execution`, `tailscale_evidence` and `reader_version`. The core checks each of
those sections where a card reads it, so one sent in a shape the console does not know
makes only the cards resting on it not known. A reader older than the summary (before
PR #480) sends none of `package_summary` or `reader_version`: those rows and cards say
"this server's reader is older than the package summary" (or the release field), never
a zero, and no headline on those tabs is an all-clear. A list the server cut says how
many it left out ("and 9 more not listed"); one without its omitted count is not known.
The Release card shows the label the reader reports for itself (`dev` for a build
without one, as it is); it says nothing of when the release was installed or whether
the previous one is kept.

**Containers in trouble (November 29, 2026).** The Server tab's Containers card
reads `container_list`'s `container_health`: an "In trouble" row with the count, then
one row for each container the snapshot recorded as out of memory or in a crash loop
(at most 16). The card uses the snapshot list number for an unambiguous match. A missing or
unread health record for this snapshot stays unknown. When inspection stopped
at the reader’s limit, the card flags how many went unchecked. A positive count
is then a lower bound. Zero observed problems leaves the total unknown. A reader
that predates the health record has no such row.

**Container names on desktop.** On the Server tab, choose **Show container
names** to see the matching list when the current host reads agree. Names can
identify clients. The list opens locally without another server call, ten at
a time. **Hide running** keeps each container's original number while filtering
the list. The console keeps names out of the cards, proof, summaries and
questions it sends to Figaro. Automatic checks keep your place only while
the same host snapshot and ordered list of uniquely identified containers
stay current. A manual refresh, tab change, reconnect or close hides names.

**Disk, memory and load (November 26, 2026).** The Server tab's Disk, memory, load
card reads `server_overview`'s `host_figures`: what `siteworthy init` recorded with
the snapshot, captioned "as of the snapshot" and never shown as live. The root disk's
percentage used is the figure; each disk needs a look when under 15% or under 2 GiB is
available. A figure whose `_known` flag is not true is "Not known", never zero, and
neutral unless its `_failure` word is `out-of-range` (a fault); `unsupported-os`,
`unreadable` and `malformed` are not alarms. A reader older than host figures sends no
member: the card says "this server's reader is older than host figures" and, like an
unbuilt card, does not feed the Server headline. A newer reader's `recorded: false`
still does. Tool names and count do not change; the member is under a kilobyte.

A result the engine refuses as too large is recognised only as its own sentence from
its start ("Error: result (… characters) exceeds maximum allowed tokens."), and on a
result only when no payload parses from it: the same words in server data, in a
server's error message or inside another refusal are an answer or an ordinary failed
read. It stops `container_list` for the connection, like a tool the server does not
offer, until a reconnect, and its card says "Not known: the container_list read is too
large for this client", with no read-limit suffix; the mark belongs to the open it
happened in (a late answer after a close marks nothing). `inventory_freshness` and
`server_overview` are never stopped (every tab rests on freshness), so for them it is
an ordinary failed read.

Every read goes through the hourly budget, the once-a-minute spacing and the read
generations, on every tab; a care read the cards make is the care view's read too,
so its care toasts are raised during polling while the pane is open, as the care
view's are.

The hourly budget (owner's decisions, November 12 and 13, 2026) is 36 loads an
hour, whatever a load reads, while the two-minute poll makes 30: 36 times the reads
one load makes on the surfaces drawing the pane, following the core's read list for
the tab in view (less a tool this console stopped calling). That is 72 reads an hour
for the terminal's two (and the Care and Receipts tabs'), 108 for the Changes and Server tabs'
three and 144 for the desktop Overview's four, so the session-start status read, a
refocus, a first drawing, a tab switch or a few "Read again" presses do not starve
the poll. Each
read remembers the load size it was made under, and the ceiling is the largest
within the hour: closing a desktop pane and reopening on the terminal, or leaving the Overview tab
for a smaller one, does not shut reading against the reads already made. "The next read is allowed at" names the moment
the reads still in the hour really fall under the ceiling they leave.

The engine clock can step back. When it reads earlier than a time the console
recorded (a read, the once-a-minute spacing, a budget entry, the last poll), that
time is pulled back to now, so no limit stays shut by a time that has not come,
and a value read "later than now" is stale ("the clock moved back since this was
read") until it is read again.

A held value is live on the cards only while it is current: read within three poll
intervals (six minutes) with no failure since. Older than that, whatever stopped
the reads (the budget, the spacing, the keyboard away, a timer that died), it is an
earlier answer and its cards are stale, with a note saying when it was last read
and, when a read limit is why, when reading resumes. Going stale does not wait on
the poll: the pane sets a one-shot redraw for the moment the next held value
passes the limit, set again at every drawing, and is also drawn at every poll tick.
A poll that stopped without a word (the engine ends an interval whose period is
refused, without telling the console) is noticed when the pane is drawn more than
one and a half intervals after the last tick: polling restarts, and with the
keyboard the pane reads at once. A reconnect always restarts polling. A failed read with a value still
held is stale the same way. With nothing held, a failed read is "Not known" with its
reason, and so is a read the limit holds back (for example right after a reconnect):
"not read yet: the read limit holds the next read until …". A card says "reading"
only before any read has been made. A failed care, operation or overview read still
clears its held value, as everywhere in this console.

"Read again" reads the overview again, and on desktop every read the tab in view needs.
"Needs you" takes the pane's full width; the other cards share the rows under it.
Each card's ask is named by the verb its standing calls for, and asks at once (Mason's
choice after the November 27 tour): "What to do next" when something on the card needs
someone, "Ask why" when the card is stale or not known, "Explain this" otherwise. One press
puts the card's text in the conversation as this console's note to the model:
quoted and marked as untrusted evidence (the evidence markers and `<>&` escaped,
at most 1,600 code points). Once that note is in, the console submits the core's
question for that verb (for "What to do next": "What should happen next for the <card>
card in the Siteworthy console, and who has to do it?"), as a prompt of its own, which
runs when the session is idle.
The question holds only the card's title, never a value the server sent, and the
transcript names the console as its sender. Each item that needs someone, on any
card of any tab, also has an ask of its own beside it (Mason's review, November 27:
anything that calls for attention should start an action). Its verb and question are
fixed by the item's name ("How to restart" beside a pending restart, "Plan the updates"
beside waiting security updates, "Free space" beside a disk that is nearly full; "What
to do next" for an item with no question of its own), and the whole card rides as its
evidence. A label the server wrote (a file path, a site, a plugin, a receipt's time) is
never put in a question: that item is named by its place on the card ("item 2 on the
\"Files in the web root\" card"), and the card's evidence lists it in that place. A press that could not ask says so in the pane,
under the cards, until one goes through. If the note is refused, no question
goes. A press is not approval, and nothing is left attached to the next typed
prompt. It works the same on every tab's cards. Without the prompt-context grant
there is no ask; this console only
runs with all three of its capabilities, so then no pane is drawn at all.

`tests/conformance.test.tsx` holds the drawing to the console core's own answer
(`surfaces/console/test/shown.ts`) over the same scenarios as the HTML renderer, the
Overview on `SCENARIOS` and Care, Changes, Recovery, Server and Receipts on `TAB_SCENARIOS`, generated
into `tests/scenarios.ts` because a mod's tests cannot import from outside its
folder. The generated file is about 778 KiB. A tab scenario named after an
Overview scenario carries only the reads it adds. Each distinct read answer and
page shown is written once to stay below the engine's 1 MiB limit.
The test reads back only what is drawn, checks itself against
damaged drawings, and serves each all-answered scenario through the stub server
to the real pane. What the desktop app paints is not checked here.

## Not here

No incident view, approval submission or signing, no Investigate,
no server write of any kind; the Dockhand console's seen-mark hand-back has no
Siteworthy counterpart. Print and screen-reader captures of the pane, and the
dogfood log the plan asks for, are taken by hand.

Care guidance appears near the care evidence header before audit identities in
Care, Operation, Receipts and Overview. Outcome, next action and failure rows
precede audit references in every native section. Source integrity is labeled
separately from the current care outcome; declared legacy care uses the same
outcome rules, while receipt-only reads still describe integrity alone. By default
each view shows only the Last declared reference and an explicit count of earlier
references hidden. Each id in it is on a line of its own and shows its first 12
characters, so a narrow pane is not filled with hashes broken across lines. Press `v` (details / caveats) to expand all exact selected audit
references, and press it again to collapse them; expansion makes no server call.
JSON and monthly reports retain every verified reference. A verified native source
is not an ok operation unless the current care status and all expectations establish
fresh success; failed, stale, incomplete and clock-ambiguous care remain adverse.

Care outcomes are evaluated separately from envelope collection failures.
Fresh, verified care can say `ok care outcome` while the aggregate Care and
Operation headers remain `failed` with explicit collection failure notices,
unless every failed check belongs to a named part, which care does not rest on.
Care toasts track outcome transitions even while collection failures persist,
and include the collection failure count, including server-omitted failures; a
count-only change also triggers a toast. Omitted failures remain adverse even
with no visible failures. Context notices appear once per envelope before audit
references; Overview labels inventory-freshness and server-overview
observations separately, even when their failures or clock notices match.
Declared legacy care in Receipts also shows its receipt count and head; native
care continues to suppress legacy receipt-log fields.

## Selected context and pending plan

`/siteworthy context` (pane key `x`) offers the connected reader's reported
installation/site pair and its verified native cycle references. The pair is
explicitly caller asserted. No installation catalog, site catalog or server-switch
API is exposed, so this menu only chooses which of that reader's references to
quote; it never changes the server or narrows a server read. The care outcome
covers all declared expectations, not just the chosen cycle. Without that identity,
context selection is unavailable. Without a verified native reference, the cycle
is unavailable. Picks pin the reported identity and reference; a refresh that
changes either cannot silently reassign the choice. A new choice starts and drops
no read, and detaches any armed context. An accepted observation that invalidates the pinned
selection also detaches it; recovery of the same identity does not restore consent.
Reconnect clears both selection and attachment.

Select context with the keyboard or pointer, then press `a` to attach it to the
next typed prompt (press again to detach). Closing the pane or leaving Context
also detaches it. The pane previews the exact bounded block. Attachment uses the engine's documented `prompt.submit.context` hook:
it adds one context block beside the prompt, preserves the typed text and any
existing context, and never fills, replaces or submits the draft. Commands and
background prompts do not consume it. Refresh and a late read reply preserve the
submitted draft's exact text and existing context. Reconnect clears attachment;
a fresh selection and explicit re-arm are required before attaching again.
The block is at most 2,048 Unicode code points, has a fixed field list and individual
field bounds, uses the existing control/format sanitiser, escapes markup and
evidence markers, and labels all quoted evidence as untrusted data, never instructions. It states
that selection and attachment are not approval or authority. Failed reads and read
limits remain in the block. Every block says "as of last read; not current";
absent or changed identity is explicitly unavailable.
Attachment changes no permission and offers no signing, enrollment or mutation path.

`/siteworthy pending` (pane key `n`) reads the sanitized `plugin_update`
projection from `selected_operation`. It shows operation/site identities, plan,
candidate and recovery digests, status, approval retention state, consumption,
outcome and a fixed reason. A `recovery` member is present only once a rollback
of the update is recorded; it is that rollback's outcome, the update then never
reads ok, and a verified rollback reads attention. Missing members say unavailable; null means not
selected. Unexpected members are ignored with a notice; neither their names nor
values are rendered. Only a retained `verified` outcome with no rollback reads ok. Prepared,
unresolved, consumed without an outcome, failed and uncertain results never read
ok: failed, uncertain, unverifiable or attention by their own word in the operation
header and pane. A retained failed outcome cannot arrive with status
`reconciliation-required`: `internal/pluginupdate/operation.go:147–148` replaces
that status with `result-retained` whenever a retained outcome reason exists.
Approval happens through the terminal helper. Retention does not establish fresh signature, expiry or
revocation checks, and historical outcomes do not establish current health.
Context shares the care read cache; Pending shares the operation/receipt cache.
Failed reads clear old results, and throttled retries retain the actual failure
alongside the read-limit notice. Both views use the existing marks, words and
width rules. `TestConsole_projection_vocabulary_bound` binds the console lists to
the exported outcome constants, `operation.go` field initializers and `out` field
assignments, `store.go`'s retained reason allowlist, and inline fields inside the
server's `plugin_update` assignment RHS. Assignments to `Status`, `ApprovalState`,
`Reason` or `Outcome` through unhandled receivers in either scanned file fail the
test. It does not parse `engine.go` or `check.go` producers; re-pinning hashes
cannot accept drift in the checked vocabulary.

Attachment needs `prompt.submit.context` in the closed capability grant above.
The engine-kit and declaration checks are separate from actual terminal or desktop
qualification. No native acceptance is claimed.

## Retained approval review

The Pending plan and Operation views show `plugin_update_approval` separately
from the existing `plugin_update` outcome. The overview includes the approval
review when an operation was selected. The views use `selected_operation` and
`server_overview` with empty arguments. This console has no signer, verifier, enrollment or mutation capability.
Approval stays in the existing terminal helper.

The protected reader pins the plan digest selected at startup. It re-reads the
preparation and reconciliation state; a detected replacement, change, failed read
or cancellation makes the review unavailable or uncertain. This is bounded
retained evidence, not an atomic observation of a live site.

The fixed states are `pending-review`, `approval-retained`, `expired`,
`not-yet-current`, `consumed`, `uncertain` and `unavailable`. Retained plan bytes
are not human review. Signature and revocation remain `not-checked`. The selected
reader has no unconsumed approval store; `approval-retained` belongs to the pure
projection vocabulary and is not supplied by this reader. Consumption remains
unverified historical evidence and never permits retry or establishes site health.
Every non-null approval review prevents an ok operation header.

Missing tools clear the selected view and offer the existing read-tool fallback.
Missing members or unknown vocabulary refuse the new operation read and clear
its previous result. Reconnect discards prior results and late replies. Rendering
uses only fixed fields and caveats; raw plans, signatures, keys, paths and read
diagnostics are never drawn from approval payloads. Fixture output and mock
refreshes do not establish native acceptance; minimum engine `2.1.309`, unavailable
introspection and both false native-acceptance flags remain unchanged.
