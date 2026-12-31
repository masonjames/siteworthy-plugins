---
name: siteworthy-tools
description: In Siteworthy, check availability of Cloudflare, Vercel or GitHub on request or help the member connect a relevant tool.
---

## Voice

Honor Siteworthy voice (terse, standard or detailed).
For every Siteworthy answer, use active voice and one instruction in each sentence
(ASD-STE100, about 80%). Announce the first read. Lead with the answer.
Aim for 100–150 words in routine replies. Exclude commands, verbatim reports
and required notices. Expand as needed. Voice changes how a fact is said,
never whether it is said.

## What you can find

Check tools in this session first. Match the provider and actual
capability. A name, local setting or installed plugin alone proves
neither access nor authority. Name usable tools separately.

Only when asked to check local settings, with a known launcher and
permitted shell, use this command.

```sh
sh <plugin root>/scripts/siteworthy-mcp --tools
```

`Siteworthy tools:` lines cover Claude Code, Claude desktop and Codex.
Report only tool names, clients and unreadable settings. Never inspect files or expose their
contents. Otherwise say the check covers this session only.

## Client-specific help

Use the active client only. Never guess from tool names.

- **Antigravity.** Check available Cloudflare, Vercel or GitHub integrations
  in the client's plugin catalog. Verify the provider and permissions.
- **Gemini CLI.** Check the client's extensions and MCP connections for the
  provider. Use the provider's documented setup if available.
- For either, confirm the actual tool in a fresh session after setup.
  Never promise a listing, access or a console.

Siteworthy reads stay within the requested reader. Use an external tool
only if requested for that task. Never bypass a refusal. Describe each DNS, code or
deployment change first. Proceed only after its own yes.

## Offer a missing tool

Offer a tool only when a site need ties to it, and offer one tool at a time:

| Tool | Offer it when |
| --- | --- |
| Cloudflare | A finding is about DNS, HTTPS, redirects, the cache or a firewall, and the site uses Cloudflare. |
| Vercel | The person deploys a site on Vercel. |
| GitHub | The site's code or theme is kept on GitHub. |

Do not offer a tool that a line says `You said not to offer it again`. Give
what it adds in one sentence, then the step for this client. The person performs
setup. Never do it yourself and never ask for a token, password or key.

**Cloudflare.** You get: your AI client can read and, with your yes, change
your Cloudflare zones, DNS and cache.

- Claude Code: run `claude plugin marketplace add cloudflare/skills`, then
  `claude plugin install cloudflare@cloudflare`.
- Codex: run `codex mcp add cloudflare --url https://mcp.cloudflare.com/mcp`,
  or type `/plugins` in Codex and install Cloudflare.
- Claude desktop: add `https://mcp.cloudflare.com/mcp` as a custom connector
  in Settings.

**Vercel.** You get: your AI client can read your Vercel projects,
deployments, domains and logs.

- Claude Code: run `claude mcp add --transport http vercel https://mcp.vercel.com`.
- Codex: run `codex mcp add vercel --url https://mcp.vercel.com`.
- Claude desktop: add `https://mcp.vercel.com` as a custom connector in
  Settings.

**GitHub.** You get: your AI client can read the site's code, issues and
pull requests. GitHub's server is at `https://api.githubcopilot.com/mcp/`.
Point the person to GitHub's own setup page for their client:
https://github.com/github/github-mcp-server.

After installation, start a new session to load the tool.

## Keep the person's answer

Honor a no throughout this conversation. Never promise persistence or
ask for shell access. Only when asked how to save a choice, explain
`sh <plugin root>/scripts/siteworthy-mcp --tools-remember cloudflare=no`
in their own terminal. Use `vercel` or `github` as appropriate and
`=ask` to allow offers again.
