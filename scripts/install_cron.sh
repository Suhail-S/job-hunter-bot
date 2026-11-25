#!/usr/bin/env bash
# Adds two lines to your crontab: the daily search (time and timezone from config.toml) and the listener that answers
# buttons and commands (started every minute, listens for 55 seconds). Run again after changing the time. Remove with:
#   scripts/install_cron.sh remove
set -euo pipefail
DIR="$(cd "$(dirname "$(readlink -f "$0")")/.." && pwd)"
old="$(crontab -l 2>/dev/null | grep -v '# jobbot$' || true)"
if [ "${1:-}" = "remove" ]; then
  printf '%s\n' "$old" | crontab -; echo "Job bot lines removed from crontab."; exit 0
fi
# The schedule is written in config.toml's timezone; cron runs on this machine's clock.
read -r MIN HOUR <<<"$(python3 - "$DIR/config.toml" <<'PY'
import sys, tomllib
from datetime import datetime
from zoneinfo import ZoneInfo
s = tomllib.load(open(sys.argv[1], "rb"))["schedule"]
h, m = map(int, s["time"].split(":"))
local = datetime.now(ZoneInfo(s["timezone"])).replace(hour=h, minute=m).astimezone()
print(local.minute, local.hour)
PY
)"
mkdir -p "$DIR/data"
{
  [ -n "$old" ] && printf '%s\n' "$old"
  echo "$MIN $HOUR * * * $DIR/jobbot.sh run >> $DIR/data/cron.log 2>&1 # jobbot"
  echo "* * * * * $DIR/jobbot.sh listen >> $DIR/data/cron.log 2>&1 # jobbot"
} | crontab -
echo "Installed. Daily search at $(printf '%02d:%02d' "$HOUR" "$MIN") on this machine's clock ($(date +%Z)). Log: $DIR/data/cron.log"
