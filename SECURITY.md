# Security

Report a security problem privately. Do not post it in GitHub issues or in Discord.

## How to report

1. **From the plugin (best).** In your AI app, say "feedback" and choose
   **security**, or open the Siteworthy console and use **Send feedback**.
   Read the report, then press Send. The plugin removes site addresses,
   server names, IP addresses and secrets before you see the report.
2. **By email.** If you cannot use the plugin, write to
   security@siteworthy.dev.

Mason James reads every security report. The report becomes a private issue.
It is not made public.

## What to include

- What you saw, and what you expected.
- How to make it happen again, if you know.
- The plugin version, from your AI app's plugin list.

Do not send passwords, keys or tokens. If a secret was exposed, say which kind
it was (for example, "an SSH key"), not its value. Then change that secret.

## What counts

- Figaro or the console shows data from a site or server that is not yours.
- A secret appears in an answer, a report or a log.
- A tool changes something without your approval.
- The plugin connects somewhere that it should not.
