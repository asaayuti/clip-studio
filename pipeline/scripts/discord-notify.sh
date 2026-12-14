#!/usr/bin/env bash
# Kirim digest pantauan Discord MotionKlip ke log, notifikasi desktop, dan HP (ntfy).
# Pakai: ./scripts/discord-notify.sh < digest.txt
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
LOG="$ROOT/docs/discord-feed.log"
TOPIC_FILE="$ROOT/scripts/.ntfy-topic"

body="$(cat)"
if [ -z "${body//[[:space:]]/}" ]; then
  echo "discord-notify: body kosong, dilewati" >&2
  exit 1
fi

ts="$(date '+%Y-%m-%d %H:%M:%S %Z')"
{
  printf '===== %s =====\n' "$ts"
  printf '%s\n\n' "$body"
} >> "$LOG"

if command -v notify-send >/dev/null 2>&1; then
  # Buang baris kosong, ambil 3 baris pertama, potong supaya tidak kepanjangan.
  short="$(printf '%s\n' "$body" | sed '/^[[:space:]]*$/d' | head -n 3 | cut -c1-160)"
  notify-send -a "Motion Klip" -u normal -i dialog-information \
    "Motion Klip — notif baru" "$short" || true
fi

# Push ke HP lewat ntfy.sh. Topik disimpan di scripts/.ntfy-topic (mode 600),
# jangan di-commit / jangan dibagikan.
if [ -f "$TOPIC_FILE" ] && command -v curl >/dev/null 2>&1; then
  topic="$(tr -d '[:space:]' < "$TOPIC_FILE")"
  if [ -n "$topic" ]; then
    push="$(printf '%s' "$body" | head -c 3500)"
    curl -sS -m 12 \
      -H "Title: Motion Klip" \
      -H "Tags: bell" \
      -H "Priority: default" \
      --data-binary "$push" \
      "https://ntfy.sh/$topic" >/dev/null || echo "discord-notify: push ntfy gagal" >&2
  fi
fi

echo "discord-notify: tercatat di $LOG"
