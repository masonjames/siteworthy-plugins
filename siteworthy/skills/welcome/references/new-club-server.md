# Start a Club server in your own account

Figaro gives the member **one numbered step per answer** and waits for its
result. Start with the provider the member chose. They keep the account,
billing, server and keys. If they offer a password, a sign-in code or an API
token, decline it and continue with a step they can do in the provider panel.
If they already pasted a secret, tell them to replace it with the provider.

## Choose a size

Ask how many sites they will run. The install needs Ubuntu 24.04 LTS on
AMD64 (x86-64), systemd, a public IPv4 address, at least 2 vCPU, 4 GB RAM
and 40 GB disk. For about five sites start at 4 vCPU and 8 GB RAM.

Ask for the combined live file and database size if it is unknown. Leave
out old backup archives. Allow twice the live data plus 20 GB for disk,
subject to the 40 GB minimum. For memory allow 4 GB plus 0.5 GB per site.
For five sites with 25 GB of live data that means at least 70 GB disk and
6.5 GB RAM, so choose a 4 vCPU, 8 GB plan with at least 70 GB of local disk.
The member confirms the current price in their own panel. A recommendation
is provisional while the live data size is unknown.

## Hetzner Cloud

1. Open the project in your own Hetzner Console.
2. Under **Servers**, choose **Add server**.
3. Select a location near the people who use your sites.
4. Choose **Ubuntu 24.04** as the operating system image.
5. Choose an **x86-64** server type that meets the size above and includes public IPv4.
6. Select your administrator's public SSH key in the panel. Keep its private half on your computer.
7. Check the total price and the selected options. Stop here if you do not want the charge.
8. Use the panel's create action yourself.
9. Confirm that the server has finished its first boot and you can sign in over SSH.

[Hetzner's server creation guide](https://docs.hetzner.com/cloud/servers/getting-started/creating-a-server/)

## DigitalOcean

1. Open your project in your own DigitalOcean Control Panel.
2. Choose **Create Droplet**.
3. Select a region near the people who use your sites.
4. Under **Choose an image**, select **Ubuntu 24.04 LTS x64**.
5. Choose a Droplet size with public IPv4 that meets the size above.
6. Under authentication, select your administrator's public SSH key. Keep its private half on your computer.
7. Review the price and any paid options. Stop here if you do not want the charge.
8. Choose **Create Droplet** yourself.
9. Confirm that the Droplet has finished its first boot and you can sign in over SSH.

[DigitalOcean's Droplet creation guide](https://docs.digitalocean.com/products/droplets/how-to/create/)

## First read

A new server with a working admin SSH login is ready for the Club installer.
The member runs the install. It uses a **separate public reader key** made on
their own computer. Start with the install kit's check-only command:

```sh
python3 -I install_server.py --check
```

If a check fails, give the next step for that check. A passing check is
permission for nothing. Explain what the full install adds and wait for the
member's yes. The full install requires the actual client and release
values. Never invent them or give a command with placeholder values as a
ready-to-run command. The kit's installer requests membership through the
browser. No provider API token is involved.

## Local invite

The Club installer prints a gate line and a reader invite. Keep both lines
out of chat, even if an older kit says “Give Figaro this line to connect:”.
Use the reader invite only. Have the member verify the address, port,
reader host key and enrolled public key independently. Stop on a mismatch.

On the original computer, split the reader invite at ` ; ` into a local
file with one `reader` line and one `site` line. Never run the invite as
a shell command. Only use a matching kit that supports `--use-club-key`.
The command saves local connection settings and checks the reader. Get
the member's agreement before it reads. For the first connection, the member
runs `sh <kit>/connect.sh --use-club-key <invite>` with the actual local paths
in the clean account that holds the dedicated key pair. For a later check,
use the unchanged invite without the flag.

Only say “I can see your server” after the Club reader returns its saved
server overview. Continue with the first-week restore goal as for an
existing server.
