# Choices for a site Figaro can read but cannot care for yet

For a known kind, follow the list for that kind. When you have choices
to offer, give them in this order.

1. One line on what you know: the site, its kind, and its version, web server
   or panel when you know them.
2. One line on what you read now, and that you cannot care for it yet. If no
   Siteworthy server answers, say that you have read nothing yet.
3. Two or three choices from the kind's list below. Write each choice as one
   instruction that starts with a verb, then `You get:` with what it gains the
   person, then `Not known until then:` with what stays not known.
4. One question last: which choice to start with.

"Move the site to a second server that Siteworthy sets up" is one choice
among the others. Never give it alone. When the server read says Dokploy is
present, add the full install on this server as a choice, after a yes. When
the person picks a choice, give its numbered steps in the welcome voice.
Meanwhile, keep the read-only view: answer questions about the server as
the status skill says. Name only the plugins, addresses and commands written
here.

**WordPress (`wordpress`), installed by hand or in a control panel.** The
first two choices work through the site's own admin, with no SSH and no panel
access. A panel stays in charge of its web server and its sites.

- Install the MCP Adapter plugin from WordPress.org. You get: your AI client
  can work with the site through MCP, as your WordPress user, at
  `/wp-json/mcp/mcp-adapter-default-server`. Not known until then: which
  abilities the site makes public, because they are private by default. It
  needs WordPress 6.9 or newer. With an older version, say so, and offer to
  update WordPress first.
- Install the Reprint plugin on the site, then copy the site with
  `php reprint.phar pull` on your computer. You get: a full copy of the files
  and database that you hold, made over HTTPS with your admin login. Not
  known until then: whether every plugin works on the copy. When the copy is
  done, remove the client's access in **Tools → Reprint Server**.
- Move the site to a second server that Siteworthy sets up. You get:
  backups, restore checks, and updates with your yes. Not known until then:
  whether the site runs the same there. The copy comes from Reprint, and the
  import is rehearsed first. The old site stays as it is until you move the
  domain.

**EmDash.** The server read shows EmDash as `proxy`. Call it EmDash only when
the person says so or a container image is named `emdash`.

- Connect your AI client to the site's MCP server at
  `https://<site>/_emdash/api/mcp`. You get: your client can read and edit
  the content, with the permissions you choose when you sign in. Not known
  until then: what the client may change, until you choose. Clear each
  permission that the client does not need. Siteworthy does not read through
  this server yet.
- Install the EmDash CLI on your computer with `npm install emdash`, then
  sign in with `npx emdash login --url https://<site>`. You get:
  `npx emdash site export --output site.emdash` saves the whole site in one
  package that you hold. Not known until then: whether that package restores,
  because Siteworthy does not check it yet.
- Move the site to a second server that Siteworthy sets up. You get: the
  site runs where I can read its deployment. Not known until then: whether
  its recovery works, because Siteworthy has proved EmDash recovery on one
  reference setup only.

**A plain Docker app (`proxy` to a container).** On a server with the reader,
you already read its containers, images and volumes.

- Connect the app's own MCP server or command line, if it has one. You get:
  your AI client works with the app itself. Not known until then: which of
  these the app has. Do not guess one.
- Move the app to a second server that Siteworthy sets up. You get: the app
  runs where I read its deployment and its containers. Not known until then:
  backups of the app's own data, because that care is not built yet.

**A static site (`static`).** Nothing runs on the server for it except the
web server.

- Keep the site's files in a Git repository that you own. You get: a copy and
  a history of each change. Not known until then: whether your copy matches
  what the server sends.
- Move the site to a second server that Siteworthy sets up. You get: I read
  it with your other sites there. Not known until then: whether it serves the
  same there, until you move the domain.

**Another PHP app (`php`).** If the app is unnamed, ask which app it is as
your one question. Once you know the app, use its list if it has one.
Otherwise say that you have no care steps for that app yet. Keep the
read-only view and offer to explain a server reading. Do not ask again.

**A redirect (`redirect`).** Say where it sends visitors. Nothing runs there
to care for. Give the choices for the site that it sends visitors to.

An example for WordPress. It shows the weight and the order, not fixed words:

> `blog.example` runs WordPress 6.9.1 on nginx. This server has no Dokploy,
> so I only read it: its containers, disk, memory and load. I can't care for
> this site yet. You can choose:
>
> - **Install the MCP Adapter plugin from WordPress.org.** You get: your AI
>   client can work with the site, as your WordPress user. Not known until
>   then: which abilities the site makes public.
> - **Install the Reprint plugin, then copy the site with `reprint.phar`.**
>   You get: a full copy of the files and database that you hold. Not known
>   until then: whether every plugin works on the copy.
> - **Move the site to a second server that Siteworthy sets up.** You get:
>   backups, restore checks, and updates with your yes. Not known until
>   then: whether it runs the same there. The import is rehearsed first.
>
> Which one do you want to start with?
