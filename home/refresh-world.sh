#!/usr/bin/env bash
# Refreshes the copy of the world that the GitHub render job pulls over Tailscale.
#
# The copy comes from the newest backup (restic, daily "auto" or "on-demand"), not from
# the running server, so the render job always reads a world that isn't being written to.
# It holds only what BlueMap needs:
#   world/dimensions/minecraft/*/region   block data (rewritten only where it changed)
#   world/level.dat, world/data/minecraft/world_gen_settings.dat   with the seed zeroed
#   maps/, packs/   the server's BlueMap map settings and resource packs
#   copy-info.json  which backup it came from, whether the copy is complete, and the Minecraft and
#                   BlueMap versions to render it with
# No player data, server settings or database passwords are in it.
#
# Run from the crontab of the user who owns the backups after the 05:00 backup:
# Worldtastic's admin page can also run it at any time, through its backup agent.
#   15 5 * * * $HOME/worldtastic/bluemap-renderer/home/refresh-world.sh >> $HOME/worldtastic/bluemap-world.log 2>&1
set -Eeuo pipefail

BACKUP_ROOT=${BACKUP_ROOT:-$HOME/worldtastic/backups}
# The live server's folder, for its BlueMap map settings. Inside a backup the server folder is wherever it
# was when the backup was taken, so that path is read from the snapshot itself.
SERVER_DIR=${SERVER_DIR:-$HOME/worldtastic/server-files/worldtastic}
COPY_DIR=${COPY_DIR:-$HOME/worldtastic/bluemap-world}
RESTIC=${RESTIC:-$BACKUP_ROOT/bin/restic}
export RESTIC_REPOSITORY=${RESTIC_REPOSITORY:-$BACKUP_ROOT/auto_backups}
export RESTIC_PASSWORD_FILE=${RESTIC_PASSWORD_FILE:-$BACKUP_ROOT/restic-password.txt}
HERE=$(cd "$(dirname "$0")" && pwd)

log() { printf '%s %s\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$*"; }
quiet() { nice -n 19 ionice -c 3 "$@"; } # stay out of the Minecraft server's way

mkdir -p "$COPY_DIR/world" "$COPY_DIR/maps" "$COPY_DIR/packs"
exec 9>"$COPY_DIR/.lock"
if ! flock -n 9; then
  log "another refresh is already running; skipping"
  exit 75
fi

# The newest backup. "before-restore" ones are left out: they hold a world that was replaced.
# Its server folder is the path that isn't Worldtastic's own data (the database copy, .env, timeline images),
# which are elsewhere under ~/worldtastic.
read -r snapshot snapshot_time snapshot_server < <(
  quiet "$RESTIC" snapshots --tag auto --tag on-demand --json --no-lock |
    python3 -c '
import json, os, sys
s = max(json.load(sys.stdin), key=lambda s: s["time"])
home = os.path.expanduser("~/worldtastic/")
server = next(p for p in s["paths"] if not p.startswith(home) or p.startswith(home + "server-files/"))
print(s["short_id"], s["time"], server)'
)
log "refreshing from backup $snapshot ($snapshot_time)"

# Mark the copy incomplete while it changes, so a render started now refuses it.
printf '{"complete": false, "snapshot": "%s", "startedAt": "%s"}\n' "$snapshot" "$(date -u +%Y-%m-%dT%H:%M:%SZ)" >"$COPY_DIR/copy-info.json"

# Only files that differ from the backup are rewritten; region files gone from the
# world are removed from the copy.
quiet "$RESTIC" restore "$snapshot:$snapshot_server/world" --target "$COPY_DIR/world" \
  --include '/dimensions/minecraft/*/region' \
  --include /level.dat \
  --include /data/minecraft/world_gen_settings.dat \
  --overwrite if-changed --delete --retry-lock 20m

quiet python3 "$HERE/zero-seeds.py" "$COPY_DIR/world/level.dat" \
  $([ -f "$COPY_DIR/world/data/minecraft/world_gen_settings.dat" ] && echo "$COPY_DIR/world/data/minecraft/world_gen_settings.dat")

# The map settings, straight from the server, so GitHub renders exactly what the mod would.
rsync --recursive --times --delete --include='*.conf' --exclude='*' "$SERVER_DIR/config/bluemap/maps/" "$COPY_DIR/maps/"
rsync --recursive --times --delete "$SERVER_DIR/config/bluemap/packs/" "$COPY_DIR/packs/"

# The render job uses the same Minecraft and BlueMap versions as the server.
versions=$(python3 "$HERE/server-versions.py" "$COPY_DIR/world/level.dat" "$SERVER_DIR/mods")
log "versions: $versions"

python3 - "$COPY_DIR/copy-info.json" "$snapshot" "$snapshot_time" "$versions" <<'PY'
import json, sys
from datetime import datetime, timezone
path, snapshot, taken, versions = sys.argv[1:]
info = {
    'complete': True,
    'snapshot': snapshot,
    'snapshotTime': datetime.fromisoformat(taken).astimezone(timezone.utc).isoformat(),
    'refreshedAt': datetime.now(timezone.utc).isoformat(timespec='seconds'),
    'versions': json.loads(versions),
}
with open(path + '.tmp', 'w') as f:
    json.dump(info, f, indent=2)
import os
os.replace(path + '.tmp', path)
PY
log "world copy ready: $(du -sh "$COPY_DIR/world" | cut -f1)"
