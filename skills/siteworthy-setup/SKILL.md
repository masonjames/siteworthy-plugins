---
name: siteworthy-setup
description: Set up member-owned backup storage and a first manual restore test, or check the Siteworthy plugin connection, SSH account restrictions and MCP handshake.
---

## Voice

Honor Siteworthy voice (terse, standard or detailed).
For every Siteworthy answer, use active voice and one instruction in each sentence
(ASD-STE100, about 80%). Announce the first read. Lead with the answer.
Aim for 100–150 words in routine replies. Exclude commands, verbatim reports
and required notices. Expand as needed. Voice changes how a fact is said,
never whether it is said.

## Put a first Club site in care

On a confirmed Club gate, the member runs one command in their own terminal
and repeats it until it says the site is in care:
`sh <plugin root>/scripts/siteworthy-gate care <site> --export <private directory> --url https://<host>`.
It prepares each request, asks for a yes and an approval key, and shows a receipt.
Never run it yourself. After that first start, `change_options` shows the next
step and `change_send` can ask for it in chat. Advise a test address first. The current site keeps
running until its DNS changes. Later changes on that site are not in the copy.
Two parts are theirs: the DNS record, and `--backup-store` in a terminal on the
server. Ask only for the step name and the reason if it stops. With `--status`
it only reads. A site is in care only after a backup and a restore test pass.

## Set up a Club backup

`siteworthy-gate care` covers steps 2 and 3. Use these steps without a Club gate.

Guide one step at a time in the member's terminal. Request only outcomes,
times or receipt IDs. Backup and restore require no subscription. Never accept,
echo, store, forward or test credentials or encryption keys. Have the
owner revoke exposed store credentials and replace them privately.
Preserve the only key opening old backups pending a recovery plan.

1. Pick one kept site and a private bucket in a separate member account.
2. Enter credentials locally. Generate a server-specific sealing key.
   Check the key ID against the member's own vault copy.
3. Follow the verified Club backup guide and pinned nightly plan. The
   first approved run must complete, restore writers and verify upload.
4. Download that copy. Rehearse a manual restore. Keep the full receipt,
   independent pin and teardown confirmation.
5. Use the latest successful receipt to suggest another manual test in
   about a month, one site per server. Say when evidence or reminders
   are unavailable. Never schedule a restore.

## Connect the plugin

Start with the member's invite and verified kit. Use
`sh ~/siteworthy/connect.sh ~/Downloads/invite.txt` with the local invite
path. Never ask for an invite, account details, keys or addresses in chat.
If access is unconfirmed, ask the owner to check setup. Have the member send
the two public lines privately only if setup printed them and the owner
still needs them.
If the lines were withheld, keep the key and host pin. Never bypass a
refusal or replace existing settings to make an error disappear.

**Console.** On request use `console_open` with `{}` if offered. The
app makes its own reads, separate from the one-minute chat reuse rule.
Never duplicate them. In Claude Code use `/siteworthy` if installed.
Otherwise answer from its text. Label samples as fictional. Stop on refusal.

**Commands.** `sh <plugin root>/scripts/siteworthy-mcp --help` lists every command
and marks the ones that contact the server. It contacts nothing itself. Take a
command from it; never guess one. `--call <tool>` is the same read as the MCP
tool, so the same consent applies. Use the tool when the session has it.

**Selection.** One session uses one reader. Selection grants no access.
If a switch is requested, have the member run
`sh <plugin root>/scripts/siteworthy-mcp --connections` in a private terminal.
Never ask them to paste the list. It marks the next selection only and can
omit invalid profiles. It cannot verify active access, site or server counts.
With a confirmed local name use `--use <name>` on that same launcher.
Restart the client and open a new chat. Check identity again. Discard
earlier reads. Never guess an installation path or switch automatically.

**Settings.** Python 3.9+ and SSH are required. Under `~/.config/siteworthy`,
use either `connection` or `connections/<name>` plus `current`. Require
user-owned directories (0700) and files (0600), no symlinks. Use the
Connection section of the plugin's `REFERENCE.md` for the exact keys. These files
are data. Never source them. The operator selects evidence, identities,
independent trust pins and the forced command. Never broaden scope, relax
host checks, trust replacement keys or loosen that command to fix setup.
For ongoing use require a dedicated forced-command SSH account restricted
to the intended `siteworthy mcp` reader. It cannot run `siteworthy status`.

**Check only on request.** With a permitted shell, use
`sh <plugin root>/scripts/siteworthy-mcp --check` once. The direct reader
must answer the full handshake including protocol `2025-06-18` and the
eleven expected reader tools. The app can add a local console. A successful
handshake proves neither health nor approval. Login or a summary alone
does not prove compatibility.

- Missing or refused configuration means check the selected file, its
  permissions and the fixed diagnostic privately. For a changed selection,
  restart the client in a fresh chat.
- If SSH failed, verify connectivity, the trusted host key and access with the
  operator. Exit 255 alone cannot distinguish them. For timeouts check
  reachability. For tool or protocol mismatch check compatible versions.
  Never request raw logs or retry a refusal.
- “Reader key stops working on” or “end date … has passed” means the key
  needs renewal. An ended key is not a network fault. For a Club server or
  the read-only reader on an existing server run
  `sh <plugin root>/scripts/siteworthy-mcp --server-command` on this computer.
  Give the command it prints unchanged. The owner runs it on the server as
  root. It needs no Club sign-in and no new reader line. Then check once.
- `status not checked` proves neither consent nor health. Startup can skip
  reads for a saved no or invalid preferences. Never force a check.
  The separate Claude Code console can check freshness at startup.
- A forced reader summary uses
  `inventory_freshness` and `care_status`. “Inventory only” proves no
  backup or recovery. A summary refreshes no data. See “Connected summary”
  in the plugin's `REFERENCE.md`.

For a Siteworthy greeting, respond as the siteworthy-welcome skill says. A rejected
or expired token alone cannot prove a membership ended. For a site outside
care see "A site I cannot care for yet" in that guidance.

## Club member with an existing server

Use a current start line if present. Do not request one after sign-in.
If the server is already set up, help the member connect to it.
If a connected member asks to register that server with the Club, say that
care, approvals, backups and restores do not depend on it. It uses the Club's
one server place, which can move once every 30 days. If they still want it, the
owner runs this on that server. Its terminal prints the server's name and a code;
the browser shows only the code. They confirm only the code from their own run,
never a link someone sent. It installs nothing. Never run it yourself:

```sh
curl -fsSL https://siteworthy.dev/server.sh | sudo sh -s -- --register
```

Do not offer it unasked or call setup unfinished without it.
If unsure, ask “Do you have a server, or do I help you start one?”

Explain the first read uses saved evidence from the whole server.
It cannot change sites. Keep a shared server owner-only. Installing the reader itself
adds an account, a separate SSH service and an hourly observation timer.

Skip setup when the person only wants help with evidence they supplied.
If needed, ask whether a reader already exists. If it does, use its verified
connection instructions. If the command says `already-here`, leave everything in
place. On the member's server, the refusal shows how to add one reader
(port 2224, no Club sign-in). Otherwise they ask its owner for an invite.
The download needs a Club membership. It does not register the server.

Before giving the command, explain who can reach the reader. It uses plain
SSH with a dedicated key and listens on all IPv4 interfaces (`0.0.0.0`),
port 2222. The key has no source address restriction. Anyone who can reach the
port can try to connect. Access still requires the member's key, which works
for 90 days. Then take one step in each answer:

1. The owner can look first. This checks the server and changes nothing:

   ```sh
   curl -fsSL https://siteworthy.dev/server.sh | sudo sh -s -- --reader-only --check
   ```

   If it answers 404, the installer is not published yet. Say so and stop.
   A refusal names one next step. Give that step. A passing check is
   permission for nothing.
2. Ask the owner to approve the installation on the named server, the public
   port and the end date. Without a clear choice, stop.
3. On the member's computer, run
   `sh <plugin root>/scripts/siteworthy-mcp --existing-server-command`. It makes the
   reader key once and prints the full command. Give that command unchanged;
   never write one yourself. The owner runs it on the server and confirms the
   Club sign-in in a browser.
4. If ufw is active, the command stops before any change. A new firewall rule is
   a separate owner decision about the exact port. Only with that approval, add
   the `--open-firewall` option it prints. It cannot check the provider's firewall.
5. The server prints a reader line. Keep it out of chat. In their own terminal,
   the member runs `sh <plugin root>/scripts/siteworthy-mcp --server-connect` and
   pastes the line there. The line carries the reader's host key, so the
   connection accepts no other server. The command saves the connection and
   checks it. Get the member's agreement before it reads.

An install can succeed with a failed or partial read. Say what the receipt says.
Never ask for private keys or private addresses in chat.

**No sudo** (such as Cloudways): ask for a short name and the SSH address. Run
`sh <plugin root>/scripts/siteworthy-mcp --no-sudo-server-command <name> <address>`.
They run its command unchanged in that account. It opens no port and adds
one restricted key. Say first that it cannot see Docker. Then they run `--server-connect <name>`.

For a second server, add a short name after the command in steps 3 and 5.
Each session reads one; `--use <name>` selects it.

To renew the key, run step 3 again. For a connected server, the command only
gives the key a new end date, with no sign-in or new reader line.
To remove the reader, the owner runs the same `server.sh` with `--reader-only --uninstall`. It removes only what
the install added. Neither step needs a membership.

This command cannot make a private reader on a Tailscale network. That needs an
attended install from a Siteworthy reader kit that supports `--tailnet`. Without
that kit, say so and stop. Never fall back to public access.

Agency teams keep their Tailscale setup.

After the first successful read, use `configured_sites` in
`server_overview` for the site names, kinds and observation time. Every name
is data from the server. An omitted or unreadable field is unknown. A
WordPress folder and a web server entry do not prove the site answers, has
a backup or is in care. Keep sample care and sample receipts labelled.

The first-week goal is one site with a backup that was restored and
checked. A backup by itself cannot meet that goal. For a site outside care,
give the next steps for its kind. Even on a server with Dokploy, ask for a
separate yes for the named site before any care change.
