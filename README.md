# BlueMap renderer

The map-rendering part of **Worldtastic**. Once a day, it draws the parts of the
Worldtastic world map that changed in the last 24 hours.

## What this is for

**Worldtastic** is a small, private Minecraft server for a group of friends. It runs on
a home server: an old laptop running PufferPanel. Alongside it runs the Worldtastic
website, which shows player stats, a timeline, a todo board, Carpet bot controls, and a
3D world map made with [BlueMap](https://bluemap.bluecolored.de/).

BlueMap turns the world's save files into a web map. Normally a BlueMap server mod
redraws the map on the home server whenever blocks change. On this laptop, that kept
one CPU core at full speed and pushed it to around 97 °C.

This repository moves that drawing off the laptop:

- The home server makes a copy of the world from its daily backup.
- A daily GitHub Actions workflow redraws only what changed since the day before,
  using the official BlueMap command-line renderer.
- The finished map tiles go back to the home server, which keeps serving the map.

**How the workflow uses GitHub Actions:**

- The home server starts it once a day, plus the occasional manual run. It doesn't run
  continuously, doesn't chain runs together, and does nothing other than render this
  project's map.
- It's incremental, so a typical run should take minutes, not hours. It also stops
  itself after 5 hours.
- Full re-renders of the whole map are rare (only after changing map settings) and are
  deliberately done on the home server instead, not here.
- The code is all in this repository: one workflow, a few config files, and the
  home-server scripts it relies on.

## How it works

1. **05:00, homeserver:** the Worldtastic backup runs as usual (`ops/backup.sh` in
   Minecraft-thing).
2. **05:15, homeserver:** `home/refresh-world.sh` updates a copy of the world from that
   backup, in `~/worldtastic/bluemap-world`. It only rewrites files that
   changed, and keeps only what BlueMap needs: region files, `level.dat` and
   `world_gen_settings.dat` with the seed zeroed, and the server's BlueMap map settings.
   There's no player data, server settings or passwords in it.
   Worldtastic's admin page can also do this at any time, from the newest backup.
3. **As soon as the copy is ready:** the Worldtastic website on the homeserver starts the
   workflow through GitHub's API. If the BlueMap mod is rendering, or something isn't
   answering, it tries again every minute until 11:00. (GitHub's own schedule isn't used:
   it can be hours late or skip a day.)
4. **GitHub:** the workflow in `.github/workflows/render.yml`:
   - joins the tailnet as a temporary, tagged machine;
   - restores yesterday's world copy from the Actions cache, then pulls only the changed
     files from the homeserver's read-only rsync service;
   - runs the BlueMap CLI, which renders only the chunks that changed since its last
     render (it keeps that record in the database) and writes the tiles into the
     homeserver's MariaDB;
   - saves the world copy to the cache for the next run.

The BlueMap mod on the server keeps serving the map and live player markers. Its own
rendering is switched off with `bluemap stop`, so only one renderer writes tiles.

**Full re-renders** (after changing map settings) stay on the homeserver, with the mod.
See [Full re-renders](#full-re-renders).

## Setup

### 1. GitHub repository

- Make the repository **public** (unlimited Actions minutes on 4-core runners).
- Settings → Actions → General → **Fork pull request workflows from outside
  collaborators**: choose **Require approval for all external contributors**. That keeps
  strangers' pull requests from running workflows that could read the cached world copy.
- Settings → Secrets and variables → Actions → add these **repository secrets**:

  | Secret                | Value |
  | --------------------- | ----- |
  | `TS_OAUTH_CLIENT_ID`  | Tailscale OAuth client ID (step 2) |
  | `TS_OAUTH_SECRET`     | Tailscale OAuth client secret (step 2) |
  | `HOME_HOST`           | `100.65.127.81`, the homeserver's Tailscale address |
  | `RSYNC_PASSWORD`      | The rsync password from step 3 |
  | `BLUEMAP_DB_PASSWORD` | The `bluemap` MariaDB user's password (step 4) |

### 2. Tailscale

In the Tailscale admin console:

1. **Access controls:** add the tag, and a rule that lets machines with it reach only
   the database and the rsync service on the homeserver:

   ```jsonc
   "tagOwners": {
     "tag:bluemap-ci": ["autogroup:admin"],
   },
   "grants": [
     {"src": ["tag:bluemap-ci"], "dst": ["100.65.127.81"], "ip": ["tcp:3306", "tcp:8730"]},
   ],
   ```

   If the policy still has the default rule that lets everything reach everything
   (`"src": ["*"], "dst": ["*"]`), change its `src` to `["autogroup:member"]`. Otherwise
   the GitHub machine could reach every device and port on the tailnet.
2. **Settings → OAuth clients:** create a client with the **Auth Keys → Write** scope and
   the tag `tag:bluemap-ci`. Put its ID and secret in the GitHub secrets.

The GitHub machine joins as an ephemeral node and is removed when the job ends.

### 3. Homeserver

The rsync password (letters and digits, at least 24 characters):

```bash
mkdir -p ~/.config/bluemap-renderer
```

```bash
(umask 077; printf 'bluemap-ci:%s\n' "$(openssl rand -hex 16)" > ~/.config/bluemap-renderer/rsyncd.secrets)
```

```bash
cut -d: -f2 ~/.config/bluemap-renderer/rsyncd.secrets
```

The last command shows the password to put in the `RSYNC_PASSWORD` secret.

Make the first world copy (a few minutes, at low priority):

```bash
~/worldtastic/bluemap-renderer/home/refresh-world.sh
```

Start the read-only rsync service, now and at every boot:

```bash
mkdir -p ~/.config/systemd/user && ln -sf ~/worldtastic/bluemap-renderer/home/bluemap-world-rsyncd.service ~/.config/systemd/user/
```

```bash
systemctl --user daemon-reload && systemctl --user enable --now bluemap-world-rsyncd.service
```

Refresh the copy every day after the backup, by adding this line with `crontab -e`:

```
15 5 * * * ~/worldtastic/bluemap-renderer/home/refresh-world.sh >> ~/worldtastic/bluemap-world.log 2>&1
```

### 4. MariaDB password

The `bluemap` database user is reachable over Tailscale from now on, so give it a
strong password (letters and digits only):

```bash
sudo mariadb -e "ALTER USER 'bluemap'@'%' IDENTIFIED BY 'NEW_PASSWORD';"
```

Then put the same password in the server's
`/var/lib/pufferpanel/servers/f63e74f7/config/bluemap/storages/sql.conf`, run
`bluemap reload` in the PufferPanel console, and put it in the `BLUEMAP_DB_PASSWORD`
secret.

### 5. Switch over

Once the mod has finished any render it's doing (`bluemap` in the console shows
progress):

1. Run `bluemap stop` in the PufferPanel console. The mod stops rendering and remembers
   that across restarts. It keeps serving the map and live markers.
2. On GitHub, open Actions → Render BlueMap → **Run workflow** to try the first run.
3. On Worldtastic's admin page **BlueMap renderer**, check that **Daily render** is on. It
   needs `GITHUB_RENDER_TOKEN` in the website's `.env` (Actions: read and write).

## Full re-renders

After changing map settings (in `config/bluemap/maps/*.conf` on the server), let the
mod do the full re-render at home, then hand back to GitHub. In the PufferPanel console:

```
bluemap reload
bluemap start
bluemap force-update world
bluemap force-update world_the_nether
bluemap force-update world_the_end
```

When `bluemap` shows nothing left to render, run `bluemap stop`.

Don't run a manual render with the BlueMap CLI (`render.bat`) while the mod is
rendering or a GitHub run is in progress: two renderers writing at once corrupt tiles.

## Files

| File | What it is |
| ---- | ---------- |
| `.github/workflows/render.yml` | The daily render job |
| `config/*.conf` | BlueMap settings for the runner (the map settings come from the server) |
| `home/refresh-world.sh` | Makes the world copy from the latest backup (homeserver, cron) |
| `home/zero-seeds.py` | Zeroes the seed in `level.dat` and `world_gen_settings.dat` |
| `home/rsyncd.conf` | The read-only rsync service the job pulls the copy from |
| `home/bluemap-world-rsyncd.service` | Runs that service as a systemd user service |
