# BlueMap renderer

Renders the daily changes to a Minecraft server's [BlueMap](https://bluemap.bluecolored.de/)
web map on GitHub Actions, so the server itself doesn't have to.

## What this is for

BlueMap turns a Minecraft world's save files into a 3D web map. Normally a server mod
redraws the map whenever blocks change, which is heavy work for a small home server.
This repository moves that drawing off the server:

- The server makes a copy of the world from its daily backup.
- A daily GitHub Actions workflow redraws only what changed since the day before, using
  the official BlueMap command-line renderer.
- The finished map tiles go back to the server's database, and the server keeps serving
  the map.

**How the workflow uses GitHub Actions:**

- It's started once a day, plus the occasional manual run. It doesn't run continuously,
  doesn't chain runs together, and does nothing other than render this project's map.
- It's incremental, so a typical run takes minutes, not hours. It also stops itself
  after 5 hours.
- Full re-renders of the whole map are rare (only after changing map settings) and are
  done on the server instead, not here.

## How it works

1. **Backup:** the server's daily backup runs as usual.
2. **World copy:** `home/refresh-world.sh` updates a copy of the world from that backup.
   It keeps only what BlueMap needs: region files, `level.dat` and
   `world_gen_settings.dat` with the seed zeroed, and the BlueMap map settings. There's
   no player data, server settings or passwords in it.
3. **Start:** once the copy is ready, the server starts the workflow through GitHub's
   API. (GitHub's own schedule isn't used: it can be hours late or skip a day.)
4. **Render:** the workflow in `.github/workflows/render.yml`:
   - joins the private network (Tailscale) as a temporary, tagged machine;
   - restores the last world copy from the Actions cache, then pulls only the changed
     files from the server's read-only rsync service;
   - downloads the same Minecraft and BlueMap versions as the server uses (see below);
   - runs the BlueMap CLI, which renders only the chunks that changed since its last
     render and writes the tiles into the server's database;
   - saves the world copy to the cache for the next run.

The BlueMap mod on the server keeps serving the map and live player markers. Its own
rendering is switched off with `bluemap stop`, so only one renderer writes tiles.

### Versions

There are no version numbers to update here. `home/server-versions.py` reads the Minecraft
version from the world and the BlueMap version from the mod in the server's `mods` folder,
and the world copy passes both to the workflow. After updating the server, the next daily
render uses the new versions.

BlueMap has to support the server's Minecraft version, so update the mod along with
Minecraft. The BlueMap download is checked against the checksum GitHub publishes for it.

## Setup

### 1. GitHub repository

- Settings → Actions → General → **Fork pull request workflows from outside
  collaborators**: choose **Require approval for all external contributors**.
- Settings → Secrets and variables → Actions → add these **repository secrets**:

  | Secret                | Value |
  | --------------------- | ----- |
  | `TS_OAUTH_CLIENT_ID`  | Tailscale OAuth client ID |
  | `TS_OAUTH_SECRET`     | Tailscale OAuth client secret |
  | `HOME_HOST`           | The server's Tailscale address |
  | `RSYNC_PASSWORD`      | The rsync password (step 3) |
  | `BLUEMAP_DB_PASSWORD` | The BlueMap database user's password (step 4) |

### 2. Tailscale

- In the access controls, add a tag for the GitHub machine and a rule that lets it reach
  only the server's database and rsync ports. Make sure no broader default rule also
  applies to that tag.
- Create an OAuth client with the **Auth Keys → Write** scope and that tag, and put its
  ID and secret in the GitHub secrets. The GitHub machine joins as an ephemeral node and
  is removed when the job ends.

### 3. Server

- Create the rsync secrets file named in `home/rsyncd.conf`, readable only by its owner,
  with a long random password. Set `address` in that file to the server's Tailscale
  address.
- Run `home/refresh-world.sh` once to make the first world copy, then schedule it after
  the daily backup.
- Install and enable `home/bluemap-world-rsyncd.service` as a systemd user service.

### 4. Database

Give the BlueMap database user a strong password, and use the same one in the mod's
`config/bluemap/storages/sql.conf` and the `BLUEMAP_DB_PASSWORD` secret.

### 5. Switch over

Once the mod has finished any render it's doing, run `bluemap stop` in the server
console. The mod remembers that across restarts. Then open Actions → Render BlueMap →
**Run workflow** to try the first run.

## Full re-renders

After changing map settings, let the mod do the full re-render, then hand back to
GitHub. In the server console:

```
bluemap reload
bluemap start
bluemap force-update <map>
```

Repeat the last command for each map. When `bluemap` shows nothing left to render, run
`bluemap stop`.

Never run two renderers at once (the mod, a GitHub run or the BlueMap CLI by hand): two
renderers writing to the same map corrupt its tiles.

## Files

| File | What it is |
| ---- | ---------- |
| `.github/workflows/render.yml` | The daily render job |
| `config/*.conf` | BlueMap settings for the runner (the map settings come from the server) |
| `home/refresh-world.sh` | Makes the world copy from the latest backup |
| `home/server-versions.py` | Reads the server's Minecraft and BlueMap versions |
| `home/zero-seeds.py` | Zeroes the seed in the world copy |
| `home/rsyncd.conf` | The read-only rsync service the job pulls the copy from |
| `home/bluemap-world-rsyncd.service` | Runs that service as a systemd user service |
