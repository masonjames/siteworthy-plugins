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

## More

- [Pictures of every tab, and how to install](https://github.com/masonjames/siteworthy-plugins#readme)
- [Setup for each AI client](https://github.com/masonjames/siteworthy-plugins/blob/main/SETUP.md)
- [How the plugin works, in detail](REFERENCE.md)
- Help: say "feedback" to Figaro, or write to hello@siteworthy.dev
