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

## Set up a Club backup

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
Otherwise answer in text. Label samples as fictional. Stop on refusal.

**Selection.** One session uses one reader. Selection grants no access.
If a switch is requested, have the member run
`sh <plugin root>/bin/siteworthy-mcp --connections` in a private terminal.
Never ask them to paste the list. It marks the next selection only and can
omit invalid profiles. It cannot verify active access, site or server counts.
With a confirmed local name use `--use <name>` on that same launcher.
Restart the client and open a new chat. Check identity again. Discard
earlier reads. Never guess an installation path or switch automatically.

**Settings.** Python 3.9+ and SSH are required. Under `~/.config/siteworthy`,
use either `connection` or `connections/<name>` plus `current`. Require
user-owned directories (0700) and files (0600), no symlinks. Use the
member README's Connection instructions for the exact keys. These files
are data. Never source them. The operator selects evidence, identities,
independent trust pins and the forced command. Never broaden scope, relax
host checks, trust replacement keys or loosen that command to fix setup.
For ongoing use require a dedicated forced-command SSH account restricted
to the intended `siteworthy mcp` reader. It cannot run `siteworthy status`.

**Check only on request.** With a permitted shell, use
`sh <plugin root>/bin/siteworthy-mcp --check` once. The direct reader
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
- `status not checked` proves neither consent nor health. Startup can skip
  reads for a saved no or invalid preferences. Never force a check.
  The separate Claude Code console can check freshness at startup.
- A forced reader summary uses
  `inventory_freshness` and `care_status`. “Inventory only” proves no
  backup or recovery. A summary refreshes no data. See the member README.

For a Siteworthy greeting, respond as the siteworthy-welcome skill says. A rejected
or expired token alone cannot prove a membership ended. For a site outside
care see "A site I cannot care for yet" in that guidance.

## Club member with an existing server

Use a current start line if present. Do not request one after sign-in.
If the server is already set up, help the member connect to it.
If unsure, ask “Do you have a server, or do I help you start one?”

Explain the first read uses saved evidence from the whole server.
It cannot change sites. Keep a shared server owner-only. Installing the reader itself
adds an account, a separate SSH service and an hourly observation timer.

Skip setup when the person only wants help with evidence they supplied.
If needed, ask whether a reader already exists. If it does, use its verified
connection instructions. If `/usr/local/bin/siteworthy` exists, leave it
in place and stop the install. For a new reader, explain who can reach it.
Ask which access method the owner wants. If the verified kit lacks the
chosen option, stop.

- The standard Club reader uses plain SSH with a dedicated key.
  It listens on all IPv4 interfaces (`0.0.0.0`).
  The key has no source address restriction. Anyone who can reach the
  port can try to connect. Access still requires the member's key.
  If ufw is active, stop for a separate decision about the exact port.
  Only for this public route and with that approval, add `--open-firewall`
  with the same port. The installer cannot check the provider's firewall.
- For a private reader on an existing Tailscale network, verify that the
  installer and client support this path. Release 20 lacks `--tailnet`.
  Confirm both devices with the owner outside chat. Verify that `tailscaled`
  is active and the server's address is a `/32` on `tailscale0`. The reader
  listens on that address.
  The key works only from the member's address. The reader can start
  `tailscaled` at boot. Confirm that dependency with the owner.

Ask the owner to approve installation on the named server, the access
method, port and end date before giving the command. Require an attended
install. Without a clear choice, stop. Never fall back to public access.
Keep the private key on the member's computer. Use only the dedicated
public key file from that computer. Never ask for keys or private addresses in chat.

Verify the signed release and matching kit using an existing trusted key.
After approval, give one command for the owner to run as root from the
kit directory. Replace the placeholders locally. For `--sha256`, use the
Linux AMD64 binary's digest from the verified manifest. Commands require all
64 lowercase hex digits. Never shorten a command argument. The key expires
at the start of the chosen future date. The default port is 2222.
For a different approved port, append `--port PORT`.
For a private reader, always append
`--listen SERVER_IPV4 --tailnet MEMBER_IPV4` with distinct addresses in
`100.64.0.0/10`.
`--listen` alone does not restrict the key. Never add `--open-firewall` for
a private reader.

```sh
bash reader-only.sh install --binary <binary> --sha256 <digest> --member-key-file <public-key-file> --expires <YYYYMMDD>
```

If any value is missing, stop. Have the owner verify it locally. Never guess
a digest. If a firewall blocks access, stop for a separate owner decision.
Check the receipt for the address, port, expiry and first read. An install
can succeed with a failed or partial read. Have the owner check the live
listener. Verify the reader's host key through a trusted channel before
connecting from the approved computer. Use the `siteworthy-reader-only`
account and its dedicated key. Do not reuse a Club gate key.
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
