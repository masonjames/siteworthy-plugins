# Siteworthy

If you look after websites for other people, you probably start the day with a handful of tabs: hosting, backups, updates, and maybe a spreadsheet of who's on what. Siteworthy puts that in the AI app you already have open. You ask Figaro, its assistant, what needs you today, and the answer comes from your server's own records, along with how old they are.

You don't need a server or an account to try it. The free scan checks any public website and tells you what it found.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/today-dark.png">
  <img src="assets/today.png" alt="The Today tab: two things need you, eight of eight apps backed up, seven of eight restore tests passed, and disk use at 48%.">
</picture>

*The pictures of a server use a made-up agency with made-up clients. The scan further down is a real one, of our own site.*

## Install it

On a Mac or Linux computer, with Python 3 (the free scan also wants [Node.js](https://nodejs.org) 18 or newer):

**Claude Code**

```sh
claude plugin marketplace add masonjames/siteworthy-plugins
claude plugin install siteworthy@siteworthy-claude --scope user
claude plugin install siteworthy-console@siteworthy-claude --scope user
```

**Codex and ChatGPT desktop**

```sh
codex plugin marketplace add masonjames/siteworthy-plugins
codex plugin add siteworthy@siteworthy-agents
```

Then start a new session, or restart ChatGPT. Installing doesn't scan anything or connect to anything; it waits until you ask.

There are steps for [Antigravity](SETUP.md#4-antigravity-app-cli-or-ide), [Gemini CLI](SETUP.md#5-gemini-cli) and [OpenCode](SETUP.md#6-opencode) too, and early ones for [Cursor](SETUP.md#install-for-your-client), [Hermes](SETUP.md#7-hermes-agent-early) and [DeepSeek Harness](SETUP.md#8-deepseek-harness-dsh-early).

## Start with the free scan

Say this, with your own address:

> Figaro, check my public site example.com

Figaro tells you where the name is going before it sends it. The one we ran on siteworthy.dev took about nine seconds, though a slow site can take longer. You get back one verdict, the findings in five groups (security, speed, accessibility, SEO and what the site runs on), and one next step, with a note you can hand to your developer.

![The scan report for siteworthy.dev: 1 needs you, 5 not known, 32 holding, with a note for the developer about the DMARC mail policy.](assets/scan.png)

We left our own score as it came out. One thing needs us (our mail policy could be stricter) and five checks couldn't be answered, so they say "not known" instead of passing. Each finding also says what was read and where the check stops, because an automatic scan of a home page can't tell you everything about a site.

The scan reads what any visitor could see. It doesn't sign in, change the site or ask for your email.

## Then connect a server

During the beta, connecting a server takes an invite. If you have one, [the setup steps](SETUP.md#1-connect) take you through it, and if you don't, you can [ask for one](https://siteworthy.dev/invite). After that you can ask things like:

- "What needs me today?"
- "Which of my sites are backed up, and did the last restore test pass?"
- "What's running on this server, and how old is that information?"

ChatGPT and the Antigravity app can also open the console, which is what these pictures show. Claude Code has its own pane (type `/siteworthy`), and in an app that only does text you get the answers in the chat.

### Every app, by client

Your apps are grouped the way they are in Dokploy, with their addresses, whether they're running, and the last backup.

![The Apps tab: eight apps in four projects, each with its address, whether it is running, and its last backup.](assets/apps.png)

### Backups that have been tried

A backup you've never restored is more of a hope than a backup. When the nightly restore test is set up, Siteworthy starts a copy of each app from its backup and tells you which ones came up. Here, one didn't.

![The Backups tab: eight apps with their last backup and restore test. One says the copy did not start. Each row has Test and Download buttons.](assets/backups.png)

### Updates, with you approving

You can see each update that's waiting, with the version you have and the version you'd get. If your server is set up for approvals, you can ask for the security updates right there. A window on your own computer lists the exact changes, and nothing is installed until you approve with your own key.

![The Updates tab: three security updates waiting for approval, listed with their old and new versions, above a table of all six updates.](assets/updates.png)

This part is new. The Fix, Test and Download buttons only show up on a server with the approval setup, and we've tested them on test machines so far, not on a customer's server. A package update also has no automatic way back, and the window says so before you approve.

### Is the server okay?

Disk, processor and memory come with a plain answer (plenty of room, or not) and how they compare with last week, next to a list of what happened lately.

![The Server tab: disk at 48% with plenty of room, processor at 15% and not busy, and an activity list of backups and restore tests.](assets/server.png)

## What it can and can't do

The connection to your server is read-only. Figaro can't sign in to a site, change one or read its files, and it can't approve anything for you. The approvals above go a separate way, with a key that stays on your computer.

The scan sends one thing to `scan.siteworthy.dev`: the site's public name. When you ask about a server, what Figaro reads goes to the company behind your AI app (Anthropic, OpenAI or Google, for example), since that's who writes the answer. That includes site names, plugin versions and backup results. There's more in [what a model provider sees](SETUP.md#what-a-model-provider-sees) and the [privacy policy](https://siteworthy.dev/privacy).

## Help

Say "feedback" to Figaro and it writes a short report, takes out addresses and secrets, and shows you every line before you send it. You can also ask in [Discord](https://discord.gg/BMbMPmqr4) or write to hello@siteworthy.dev. Please send security problems [privately](SECURITY.md).

- [Setup for every client, switching sites, fixing a connection, and removing it](SETUP.md)
- [What changed in each release](https://docs.siteworthy.dev/changelog/)
- [How the plugin works, in detail](siteworthy/REFERENCE.md)

You may install, run and update the published plugins free of charge. The code is not open source; see the [license](LICENSE).
