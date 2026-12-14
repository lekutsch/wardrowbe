# Your private wardrobe app: setup guide

At the end of this guide:

- The app runs on your own small server, at an address like **https://app.your-domain.com**.
- Only people you invite can sign in, using **Face ID or Touch ID**. Nobody has a password, so there's no password to leak.
- Your family just opens the app and looks at their phone. They don't install or set up anything else.
- The server has **no open ports**. It connects outwards to Cloudflare, and Cloudflare passes visitors through.

```
Phone / laptop  →  Cloudflare (HTTPS)  →  tunnel  →  your server: Wardrowbe + sign-in service (Pocket ID)
You only, for maintenance:  Mac  →  Tailscale  →  your server
```

Budget: about €8 a month (server about €5.24, domain about €1, AI about €1). Backups are free. Plan about 45 minutes. Keep a **note** open (for example in the Notes app) to collect the values marked 📝.

---

## Part 1: OpenRouter (the AI)

1. On **openrouter.ai**, open **Credits** and add **$5**.
2. Open **Keys** and click **Create Key**. Name it `wardrobe` and set a **credit limit** of $5 as a safety net.
3. 📝 Copy the key (it starts with `sk-or-`) into your note.

## Part 2: Tailscale (maintenance access, just for you)

Your family never needs this. It lets you (and me, through you) reach the server for updates, while the server stays closed to the internet.

1. On **tailscale.com**, click **Get started** and sign in with Apple or Google.
2. Install the **Tailscale** app on your **Mac** and sign in.
3. In the admin page (**login.tailscale.com/admin**), open **Settings → Keys** and click **Generate auth key…**. Leave every option off and click **Generate key**.
4. 📝 Copy the key (it starts with `tskey-auth-`).

## Part 3: Domain and Cloudflare Tunnel

1. Create a free account at **cloudflare.com**.
2. **Buy a domain:** in the dashboard, open **Domain Registration → Register Domains**, search for a name (for example `michaels-wardrobe.com`) and buy it. Cloudflare sells domains at cost, about €10 a year.
   📝 Write down the domain, without `https://` and without `www`.
3. **Create the tunnel:** open **Zero Trust** in the left menu. If it asks you to choose a plan, pick **Free**. Then go to **Networks → Tunnels → Create a tunnel**.
   - Choose **Cloudflared**, name it `wardrobe` and save.
   - The next page shows install commands. The token in them is shortened on screen, so click the **copy icon** next to the bottom box ("cloudflared tunnel run --token …"). That copies the full command. Paste it into your note and keep **only the part from `eyJ` to the end**. 📝
   - **Leave this tab open and don't click Cancel.** The tunnel is already saved. **Continue** only becomes clickable once your server is connected, which happens during the install in Part 5.

## Part 3b: Backup storage (Cloudflare R2, free up to 10 GB)

Every night the server makes an **encrypted** backup of your photos, the database and the sign-in data, and stores it at Cloudflare R2, away from the server. If the server breaks, everything can be restored. Cloudflare only sees encrypted data. 10 GB is free, which is enough for thousands of photos.

1. In the Cloudflare dashboard, open **Storage & databases → R2**. The first time, Cloudflare asks you to activate R2 (checkout). It stays free within 10 GB.
2. Click **Create bucket**, name it `wardrobe-backup`, leave everything else as it is and click **Create bucket**.
3. Back on the R2 overview, next to **API Tokens** click **Manage**, then **Create Account API token**:
   - **Permissions:** Object Read & Write
   - **Specify bucket(s):** Apply to specific buckets only → `wardrobe-backup`
   - Click **Create API Token**.
4. 📝 Copy the **Access Key ID**, the **Secret Access Key** and the endpoint for S3 clients (`https://….r2.cloudflarestorage.com`). The secret is shown only once.

## Part 4: The server (Contabo)

1. On **contabo.com**, open **VPS** and choose **Cloud VPS 4** (8 GB RAM, about €5.24 a month).
   - **Region:** European Union (Germany).
   - **Image:** Ubuntu 24.04.
   - **Password:** choose a long root password. 📝
   - **Auto Backup:** not needed, because the server backs itself up to R2 (Part 3b).
2. Complete the order. You'll get an email with the server's **IP address**. 📝

## Part 5: Install (one line)

1. Copy the line below into your note and replace the ten `PASTE_…` values. Keep the quotes.
   ```
   curl -fsSL https://raw.githubusercontent.com/lekutsch/wardrowbe/main/deploy/private/install.sh -o install.sh && DOMAIN='PASTE_DOMAIN' CF_TUNNEL_TOKEN='PASTE_TUNNEL_TOKEN' OPENROUTER_API_KEY='PASTE_OPENROUTER_KEY' TS_AUTHKEY='PASTE_TAILSCALE_KEY' ADMIN_EMAIL='PASTE_YOUR_EMAIL' ADMIN_NAME='PASTE_YOUR_FIRST_NAME' R2_ENDPOINT='PASTE_R2_ENDPOINT' R2_BUCKET='wardrobe-backup' R2_ACCESS_KEY_ID='PASTE_R2_ACCESS_KEY_ID' R2_SECRET_ACCESS_KEY='PASTE_R2_SECRET' nohup bash install.sh > install.log 2>&1 & sleep 2; tail -f install.log
   ```
2. On your Mac, open **Terminal** and type `ssh root@` followed by your IP address, for example `ssh root@123.45.67.89`. Type `yes` when asked, then your root password. Nothing appears while you type the password, which is normal.
3. Paste your completed line and press Enter. The install takes about 10 minutes.
4. **Add the two addresses in Cloudflare.** Back on the Cloudflare tab, the tunnel now shows as connected, so click **Continue**. (If you closed the tab: Zero Trust → **Networks → Tunnels** → `wardrobe` → edit.) Add both routes:

   | Subdomain | Domain | Service type | URL |
   |---|---|---|---|
   | `app` | your domain | HTTP | `nginx:80` |
   | `login` | your domain | HTTP | `pocket-id:1411` |

5. At the end, the install prints **a login link**. Open it on your **iPhone** within 24 hours and add a passkey when asked. That links Face ID to your admin account.
6. The install also prints a **BACKUP PASSWORD**. 📝 Save it in your note and in a safe place (for example your password manager). Without it, backups can't be restored.
7. Open **https://app.your-domain.com**, tap **Sign in**, then confirm with Face ID. Done ✅

On your iPhone: open the address in Safari, tap **Share**, then **Add to Home Screen**.

---

## Inviting family

1. Open **https://login.your-domain.com** and sign in with Face ID.
2. Go to **Administration → Users**. Click the arrow next to **Add User** and choose **Create Signup Token**. One use and a 7-day expiry is a good choice.
3. Send the link it shows to the person, along with this note:

> **Your wardrobe app**
> 1. Open this link on your iPhone and enter your name and email.
> 2. When asked, allow Face ID ("Save passkey").
> 3. Open **https://app.your-domain.com**, tap **Sign in**, then use Face ID.
> 4. Tip: tap **Share → Add to Home Screen**, and from then on it opens like an app.

Everyone gets their own separate wardrobe. AI costs go to your OpenRouter key, so the credit limit caps them.

**Staying signed in:** whoever opens the app at least once every 30 days stays signed in; the app renews the sign-in by itself. After 30 days away, the app shows the sign-in page: tap **Sign in**, then Face ID. To change the 30 days, add `ACCESS_TOKEN_DAYS=60` (or another number) to `/opt/wardrowbe/.env` and run the usual update.

**Removing someone:** in **Administration → Users**, disable or delete their user. That stops new sign-ins, but the app keeps a person who is already signed in until you also block them in the app. On the server, run (with their email address):

```
docker exec wardrobe_postgres psql -U wardrobe -d wardrobe -c "UPDATE users SET is_active = false WHERE email = 'person@example.com';"
```

From their next tap on, the app shows them the sign-in page with "This account is inactive".

## Trying changes safely: test copy, updates and rollback

New features go through three steps, so your family never sees a broken app. Only a version that ran on the test copy can go live: `staging.sh` is always **test**, `update.sh` is always **live**.

**One-time setup (5 minutes):** in Cloudflare: **Zero Trust → Networks → Tunnels** → `wardrobe` → ⋯ → **Add route → Published application**. Subdomain `test`, your domain, Service URL `http://staging_nginx:80`. Save.

**The order, every time** (on your Mac, with Tailscale on, after `ssh root@100.122.117.21`):

| Step | Where | Command |
|---|---|---|
| 0. Merge the change on GitHub | GitHub only, the server doesn't change | |
| 1. Put it on test | test | `/opt/wardrowbe/deploy/private/staging.sh up main` |
| 2. Copy today's real data to test | test (live is only read) | `/opt/wardrowbe/deploy/private/staging.sh refresh` |
| 3. Check the copy | both, read only | `/opt/wardrowbe/deploy/private/staging.sh check` |
| 4. Try it on **https://test.your-domain.com** | test | |
| 5. Happy? Put exactly that version live | **live** | `/opt/wardrowbe/deploy/private/update.sh` |
| 6. Check the backup | live, read only | `/opt/wardrowbe/deploy/private/verify-backup.sh` |

The first `staging.sh up` takes about 15 minutes. On test everyone signs in with Face ID as usual and lands in their own wardrobe. Whatever is done there never reaches the real app. Problems found on test: I fix them, you merge, and it starts again at step 1.

**Letting someone else test (for example a beta tester).** Everyone signs in on the test copy with the same Face ID / passkey as in the real app and lands in their own wardrobe, with the data as it was at the last copy (step 2 gives them their current data). The test copy holds the same private photos as the real app, so only send the address to people who already use the real app.

**What `update.sh` does.** It takes the version that runs on test (not simply the newest one on GitHub), shows it and asks `yes/no`. It stops if there is no test copy or the version on test isn't merged into main yet. Changes merged after the test stay off the live app until they were on test too. In an emergency only: `update.sh --untested` puts main live without the test step.

Before it changes anything, it saves the current version and a copy of the database (the last 10 copies are kept in `/var/backups/wardrowbe-rollback/history`), and makes an encrypted off-site backup of the database and all photos. If either copy fails, it stops without changing anything.

**Your data is never part of an update.** Photos and the database live in Docker volumes (`wardrowbe_postgres_data`, `wardrowbe_uploads_data`) that `update.sh` doesn't remove: it only replaces the program. Database changes in an update only ever add tables or columns; an automatic check (`backend/tests/test_migration_data_safety.py`) blocks any change that would delete tables, columns or rows. The test copy has its own volumes, so nothing done there reaches the real data. The one command that would delete the data is `docker compose down -v` in `/opt/wardrowbe`: never run it.

**Check that the backup can be restored** (takes a minute, safe to run any time, recommended once a month):
```
/opt/wardrowbe/deploy/private/verify-backup.sh
```
It downloads the newest backup into a throwaway database, compares it with the live app and checks that every photo is in it. It ends with `OK` or `FAILED`.

**3. Something wrong after an update? Go back.**
```
/opt/wardrowbe/deploy/private/rollback.sh
```
It returns the app and the database to the moment before the last update. Anything saved in the app since that update is lost, so roll back soon. (The database as it was right before the rollback is saved in `/var/backups/wardrowbe-rollback/history` too.)

**Other test copy commands:**
- `staging.sh refresh`: give the test copy a fresh copy of your real data (everyone's clothes, outfits and photos, as they are right now). It only reads from the live system. In the test copy, reminders and notifications are switched off, so nobody gets a message twice.
- `staging.sh check`: list every person with their number of items and outfits, live next to test, to see that the copy is complete.
- `staging.sh stop`: switch it off to free memory (recommended when you're done testing).
- `staging.sh delete`: remove it and its data completely.

## If something goes wrong

- **The install log stops with an error:** send me a screenshot.
- **"Bad gateway" or an error page from Cloudflare:** check the two address rows in Part 5, step 4. The URLs must be exactly `nginx:80` and `pocket-id:1411`.
- **The login link expired:** in Terminal, connect with `ssh root@wardrobe` (Tailscale must be on), and I'll give you the command for a new link.
- **Reaching the server later:** the normal `ssh root@IP` is closed after the install. Use `ssh root@wardrobe` with Tailscale switched on.

## What runs where

| Piece | File |
|---|---|
| App stack (database, API, workers, web, nginx) | `docker-compose.prod.yml` (unchanged from upstream) |
| Sign-in service (Pocket ID, passkeys, invite-only) and Cloudflare Tunnel | `deploy/private/docker-compose.private.yml` |
| One-shot installer | `deploy/private/install.sh` |
| Update with rollback point, rollback | `deploy/private/update.sh`, `deploy/private/rollback.sh` |
| Test that the backup can be restored | `deploy/private/verify-backup.sh` |
| Test copy at test.DOMAIN | `deploy/private/staging.sh`, `deploy/private/docker-compose.staging.yml` |

The installer:
- adds swap;
- installs Docker and Tailscale (with Tailscale SSH);
- writes `/opt/wardrowbe/.env` with freshly generated secrets;
- starts Pocket ID with a temporary API key, registers Wardrowbe as an OIDC client (PKCE, no consent screen) and creates your admin account with a 24-hour login link;
- restarts Pocket ID without the API key and starts everything;
- closes every incoming port with `ufw` (except Tailscale);
- if R2 details are given, installs `deploy/private/backup.sh` as a nightly job (03:30). The job uses restic and uploads an encrypted copy of a `pg_dump`, the Pocket ID data, `.env` and the photo volume to R2. It keeps 7 daily, 4 weekly and 6 monthly backups.

Pocket ID runs with `ALLOW_USER_SIGNUPS=withToken`, so nobody can create an account without an invite link. The admin account is created before the tunnel goes live, so Pocket ID's first-run `/setup` page is never reachable from the internet. To change the AI model later, edit `AI_VISION_MODEL` and `AI_TEXT_MODEL` (photo tagging and outfits) or `AI_TRYON_MODEL` (virtual try-on: OpenRouter image models, comma-separated, tried in order) in `/opt/wardrowbe/.env` and run `docker compose -f docker-compose.prod.yml -f deploy/private/docker-compose.private.yml up -d`. `AI_TAGGING_CONCURRENCY` (default 8 here) sets how many photos are tagged at the same time during a bulk upload; lower it if your AI provider answers with rate-limit errors.
