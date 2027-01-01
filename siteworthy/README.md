# Siteworthy

Ask Figaro to check a public website, for free and without an account. If you have a Siteworthy server, ask what needs you today, and get the answer from the server's own records along with how old they are.

In Claude Code, install it with:

```
/plugin install siteworthy --marketplace masonjames/siteworthy-plugins
```

## Try the free scan

Say "Figaro, check my public site example.com" with your own address. You get one verdict, the findings in five groups (security, speed, accessibility, SEO and what the site runs on), and one next step you can hand to your developer. A check that couldn't be answered says "not known" instead of passing.

![A real scan of siteworthy.dev: 1 needs you, 5 not known, 32 holding.](https://raw.githubusercontent.com/masonjames/siteworthy-plugins/main/assets/scan.png)

The scan reads what any visitor could see. It sends only the site's public name to `scan.siteworthy.dev`, and it doesn't sign in, change the site or ask for your email. It needs Node.js 18 or newer on your computer.

## With a server

Connecting a server takes an [invite](https://siteworthy.dev/invite) during the beta. Then you can ask:

- "What needs me today?"
- "Which of my sites are backed up, and did the last restore test pass?"
- "What's running here, and how old is that information?"

In an app that can show it, the console opens beside the chat. This one is a made-up agency with made-up clients.

![The Today tab: two things need you, eight of eight apps backed up, seven of eight restore tests passed.](https://raw.githubusercontent.com/masonjames/siteworthy-plugins/main/assets/today.png)

The connection is read-only. Figaro can't sign in to a site, change one or approve anything for you. On a server set up for approvals, you can ask for an Ubuntu update or a backup test from the console, and nothing runs until you approve it on your own computer with your own key. That part is new, and so far it has only been tested on test machines.

What Figaro reads goes to the company behind your AI app, because that's who writes the answer. The [privacy policy](https://siteworthy.dev/privacy) has the details.

## What it runs and what it sends

The plugin is readable Python, shell and JavaScript, and it runs these on your computer:

- **When a Claude Code or Antigravity session starts,** a short script prints where you left off. If you've connected a server, it also asks that server for its saved status over SSH, unless you've told Figaro to ask before reading.
- **Before Claude uses a Siteworthy server tool,** another script checks the request. It lets the known read-only tools run without a prompt, asks you before reading logs or changing anything on a server, and refuses the rest.
- **While your AI app is open,** up to three small local servers answer it: one for the free scan, one that reads your server, and one, in Claude Code only, for changes you ask for in the chat. If you've set up approvals, the one that reads your server also runs the console's buttons. Either way, no change is sent until you approve it with your own key.

It talks to these places:

- `scan.siteworthy.dev` gets the public name of a site you ask it to scan. If you ask for a report by email, a week of daily checks or to send us feedback, it gets that too, and you see a feedback report before it goes.
- `account.siteworthy.dev` is only used if you sign in to a Club or Agency plan. It gets the sign-in you start yourself, and later the sign-in token that's kept on your computer, to renew it.
- Your own server, over SSH, with a key made on your computer. The private half never leaves it.

Setting up a server uses a command that downloads our installer. The plugin only shows you that command. You run it yourself, on your server, and it has a check-only option that changes nothing.

## More

- [Pictures of every tab, and how to install](https://github.com/masonjames/siteworthy-plugins#readme)
- [Setup for each AI client](https://github.com/masonjames/siteworthy-plugins/blob/main/SETUP.md)
- [How the plugin works, in detail](REFERENCE.md)
- Help: say "feedback" to Figaro, or write to hello@siteworthy.dev
