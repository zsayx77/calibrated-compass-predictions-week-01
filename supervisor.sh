#!/bin/sh
# Restart the live bot forever (until race end + 1h); log heartbeat lines.
cd "$(dirname "$0")" || exit 1
while :; do
  echo "$(date -u +%FT%TZ) supervisor starting bot" >> "$BOT_LOG"
  python3 bot.py >> "$BOT_LOG" 2>&1
  echo "$(date -u +%FT%TZ) supervisor bot exited rc=$?, restart in 20s" >> "$BOT_LOG"
  sleep 20
done
