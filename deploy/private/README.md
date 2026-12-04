# Private setup: your own server, reachable only through Tailscale

This sets up Wardrowbe on a small rented server that is **invisible from the public internet**. Only devices signed in to your Tailscale network can open it, and your Tailscale sign-in *is* your Wardrowbe sign-in, so there is no separate password to leak.

How it fits together:

```
iPhone / Mac (Tailscale on)  →  Tailscale Serve (HTTPS)  →  identity proxy  →  Wardrowbe
                                  on the server, tailnet only    (Caddy)          (prod compose)
```

The server's firewall allows **no incoming connections at all**. Tailscale connects outwards, so it still works.

You need about 30 minutes. Do the parts in order.

---

## Part 1: Tailscale (free)

1. Go to **tailscale.com** and click **Get started**. Sign in with **Apple, Google or Microsoft**. Don't use GitHub, because the app needs your login to be an email address.
2. Install the **Tailscale** app on your **Mac** (Mac App Store) and on your **iPhone** (App Store). Sign in with the same account on both and switch it on.
3. In the Tailscale admin page (**login.tailscale.com/admin**), open **DNS**:
   - Check that **MagicDNS** is enabled.
   - Scroll to **HTTPS Certificates** and click **Enable HTTPS**.
4. Open **Settings → Keys**, then click **Generate auth key…**:
   - Leave *Reusable* off, *Ephemeral* off and *Tags* off.
   - Click **Generate key**, then copy the key (it starts with `tskey-auth-`). Keep it in a note for Part 3. It is shown only once, and it expires after 90 days if unused.

## Part 2: OpenRouter key

1. On **openrouter.ai**, open **Credits** and add about **$5**.
2. Open **Keys** and click **Create Key**. Name it `wardrobe`, and set a **credit limit** (for example $5) as a safety net.
3. Copy the key (it starts with `sk-or-`) into the same note.

## Part 3: The server (Hetzner)

1. Sign up at **hetzner.com/cloud**, then create a **Project** named `wardrobe`.
2. Open **Firewalls**, click **Create Firewall** and name it `no-inbound`.
   - **Delete every inbound rule** (including the default SSH and ICMP rules), so the Inbound list is empty.
   - Leave Outbound as it is, then click **Create Firewall**.
3. Open **Servers** and click **Add Server**:
   - **Location:** the one closest to you.
   - **Image:** Ubuntu 24.04.
   - **Type:** **CX23** or **CAX11** (4 GB, about €6) if offered. Availability differs by location, so try another location if they are greyed out. Otherwise choose **CPX12** (2 GB, €9.49); the installer adds swap so 2 GB is enough for personal use.
   - **Networking:** keep **Public IPv4** switched on. The server needs it to download the app.
   - **SSH keys:** skip. You won't need to log in to the server.
   - **Firewalls:** select `no-inbound`.
   - **Backups:** switch on (about +20%). This gives you daily copies of your wardrobe.
   - **Cloud config:** paste the whole of [`cloud-init.yaml`](cloud-init.yaml), then replace `PASTE_TAILSCALE_AUTH_KEY_HERE` and `PASTE_OPENROUTER_KEY_HERE` with your two keys. Keep the quotes.
   - **Name:** `wardrobe`.
4. Click **Create & Buy now**.

The server installs everything by itself. This takes about **10 minutes**.

## Part 4: Open it

1. In the Tailscale app on your Mac, a machine called **wardrobe** appears once it's ready.
2. Open **https://wardrobe.YOUR-TAILNET.ts.net** in Safari. Your exact address is shown under **DNS → Tailnet name** in the Tailscale admin page, or next to the machine on the **Machines** page.
3. You're signed in automatically as your Tailscale account. The first page load can take a minute while the app starts.

**On your iPhone:** turn Tailscale on, open the same address in Safari, tap **Share**, then tap **Add to Home Screen**.

---

## If something goes wrong

- **No "wardrobe" machine after 15 minutes.** The auth key was probably mistyped or expired. Delete the server in Hetzner, generate a new key and create it again. You're billed by the hour, so a failed try costs cents.
- **The page doesn't load.** Check that Tailscale is switched on for the device you're using.
- **Looking at the install log.** In Hetzner, open the server, click **Console** (the `>_` icon) and log in as `root` with the password Hetzner emailed you. Then type `cat /var/log/wardrowbe-install.log`.

## Adding family later

In the Tailscale admin page, open **Machines**, click **…** next to `wardrobe`, choose **Share…** and send the invite. They install Tailscale, accept, and open the same address. They get their own Wardrowbe account and can't reach anything else on your network. The free Tailscale plan covers up to 6 people.

## What runs where

| Piece | File |
|---|---|
| App stack (database, API, workers, web, nginx) | `docker-compose.prod.yml` (unchanged from upstream) |
| Identity proxy that maps the Tailscale user to the Wardrowbe sign-in | `deploy/private/Caddyfile`, `deploy/private/docker-compose.private.yml` |
| One-shot installer | `deploy/private/install.sh` |
| Hetzner "Cloud config" | `deploy/private/cloud-init.yaml` |

The installer writes `/opt/wardrowbe/.env` with freshly generated secrets, points the AI at OpenRouter (`google/gemini-3.6-flash` for photos and outfits by default), starts the stack, and runs `tailscale serve --bg 8081` so it's published on the tailnet only. To change the AI model later, edit `AI_VISION_MODEL` and `AI_TEXT_MODEL` in that file and restart the stack.

Security notes:
- Tailscale Serve removes any `Tailscale-User-*` headers a client tries to send, and the Caddy proxy removes any client `Remote-*` and `X-Forward-Auth-Secret` headers before setting its own. Caddy and nginx listen only on the server's localhost.
- Development login (`DEBUG=true`) is never enabled. A request without a Tailscale identity is refused.
- The native mobile app signs in only through OIDC. That's handled separately when the iOS app is built.
