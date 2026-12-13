# Install Siteworthy for an invited member

Use the member's Mac or Linux account, an agency kit unpacked at
`~/siteworthy`, and the invite file supplied by the person who runs the server.
An install alone gives no access to a server. Only offer a public scan if
this session has `scan_site`. Wait for the member to request the check.

Check the member's installation source before changing anything. For an
existing private kit or an unknown source, preserve the kit and settings for
rollback and ask the operator for the signed update. Keep existing connections
in place. Use public commands only when the member chose that source and it
offers the requested release.

For a new invite:

1. Have the member sign in to Tailscale and accept the server share.
2. Run `sh ~/siteworthy/connect.sh ~/Downloads/invite.txt` with the supplied invite path.
3. If access is unconfirmed, have the member check with the server owner.
   The member sends the public key and address privately only if setup printed
   both lines and the owner still needs them. Never request keys, addresses or
   invites in chat. If setup withheld the lines, leave the existing key and
   host pin in place.
4. After the owner confirms setup, have the member rerun the same command. Look for a `connected to` line for each site.
5. Install the member's chosen client using the table below. Follow the linked steps for existing settings.

| Client | Steps in the kit |
| --- | --- |
| [Claude Code](README.md#2-claude-code) | Add `masonjames/siteworthy-plugins` with `claude plugin marketplace add`. Install `siteworthy@siteworthy-claude` and `siteworthy-console@siteworthy-claude` with `claude plugin install --scope user`. Start a new local `claude` session and type `/siteworthy`. |
| [Codex or ChatGPT desktop](README.md#3-chatgpt-desktop-or-codex) | Run `codex plugin marketplace add masonjames/siteworthy-plugins`, then `codex plugin add siteworthy@siteworthy-agents`. Start a fresh session or restart ChatGPT desktop. |
| [Antigravity](README.md#4-antigravity-app-cli-or-ide) | With the adapter in the kit, run `agy plugin install ~/siteworthy/siteworthy`. |
| [Gemini CLI](README.md#5-gemini-cli) | With the extension in the kit, run `gemini extensions link ~/siteworthy/siteworthy`. Start a new session. |
| [OpenCode](README.md#6-opencode) | For V2 run `sh ~/siteworthy/connect.sh --client opencode`. For V1 use the linked renderer command. Merge the printed settings, then run `opencode mcp list`. |
| [Hermes Agent](README.md#7-hermes-agent-early) | Connect on the gateway host under its own account. Run `sh ~/siteworthy/connect.sh --client hermes`. Follow the linked steps for the settings, skills and optional morning note. |
| [DeepSeek Harness](README.md#8-deepseek-harness-dsh-early) | From the project folder, run `sh ~/siteworthy/connect.sh --client dsh > ~/siteworthy/dsh.patch.yml`, then `dsh web --patch ~/siteworthy/dsh.patch.yml`. |

In the new session, ask “How old is the saved inventory?” Report the age the
reader returns, or its connection error. If the reader has no observation,
say so.
