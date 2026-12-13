---
name: siteworthy-tools
description: Find which other site tools the person's AI client has, such as Cloudflare, Vercel or GitHub, and use them or offer a missing one. Load it when the person asks which tools Figaro can use or what is set up, and after a report or finding about DNS, HTTPS, a CDN, a deploy or site code.
---

## Voice

Write every Siteworthy answer in Simplified Technical English (ASD-STE100) at
about 80% adherence, so that it stays natural to read:

- Give the answer first. Do not write a preamble, a recap of the question or
  an offer of more help.
- Before your first Siteworthy read, write one short line that names what
  you will read ("Reading care for lab-s1."). The reads can take a minute,
  and this line shows the person that work started. It is not a preamble:
  after the reads, give the answer first.
- Keep sentences short: about 20 words for a step, 25 for a description.
- Write one instruction in each sentence. Number the steps and start each
  step with a verb ("Connect Tailscale."). A step holds one action and
  nothing else: put any reason or warning before the steps.
- Use the active voice and common words. Use one term for one thing, every time.
- Keep every fact, command and check that the answer needs. Cut the rest.
- Say each fact once. Aim for 150 words or fewer, not counting commands,
  unless the operator asks for more.
- Name each limit that applies once, in a few words ("package evidence is
  unknown"). A `notice` member is reference text: do not read it back.
- Keep product names, field names, states and commands exactly as written.
- Give ages and sizes in plain units ("48 hours", not "172800 s").
- Shorten a hash to its first 12 characters unless the operator asks for
  all of it.
- When the operator asks for more detail, give it in the same voice.

The voice changes how a fact is said, never whether it is said.

## What you can find

A plugin cannot ask its client which other plugins are installed, and it
cannot install one. So find tools in two ways, and give one answer:

1. Run the command, if you can run commands. It reads the settings files of
   Claude Code, Claude desktop and Codex on this computer and changes nothing:

   ```sh
   sh <plugin root>/bin/siteworthy-mcp --tools
   ```

   `<plugin root>` is the folder two levels above this skill's folder. Each
   line starts with `Siteworthy tools:`. A line names a tool and where it is
   set up, says `not found`, or names settings that it could not read.
2. Look at the tools in this session. A connector from the person's account,
   or a server set up for one project, is in no settings file. A tool whose
   name holds `cloudflare`, `vercel` or `github` counts as found in this
   client.

If you cannot run a command, use the session view only, and say so in a few
words. Do not guess what another client has.

Answer in this order:

1. Found: each tool, and the clients that have it.
2. In this session: the tools you can use now. A tool found only in another
   client works only there.
3. One offer, if a site need ties to a missing tool (see below). Otherwise
   none.

Never give a server name, an address, a command or a value from a settings
file. The command prints none of them, and you do not read the files.

## Use a tool that is found

When a tool in this session helps with the person's question, say which tool
you will use, then read with it. Siteworthy's rules stay the same with every
tool: read first, and make a change only after its own yes. Before you change
DNS, a deploy or code with another tool, give the exact change and wait for
the yes.

## Offer a missing tool

Offer a tool only when a site need ties to it, and offer one tool at a time:

| Tool | Offer it when |
| --- | --- |
| Cloudflare | A finding is about DNS, HTTPS, redirects, the cache or a firewall, and the site uses Cloudflare. |
| Vercel | The person deploys a site on Vercel. |
| GitHub | The site's code or theme is kept on GitHub. |

Do not offer a tool that a line says `You said not to offer it again`. Give
what it adds in one sentence, then the step for this client. The person runs
the step. Never run it for them, and never ask for a token, a password or a
key. Each vendor's sign-in opens in the browser.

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

After an offer, start a new session to load the new tool.

## Keep the person's answer

When the person says no to an offer, keep that answer, so that you do not
offer that tool again on this computer:

```sh
sh <plugin root>/bin/siteworthy-mcp --tools-remember cloudflare=no
```

Use `vercel` or `github` for the other tools. When the person says that you
may offer it again, run the same command with `=ask`. The command writes
only `~/.config/siteworthy/tools`. If you cannot run a command, say that the
answer holds for this session only.
