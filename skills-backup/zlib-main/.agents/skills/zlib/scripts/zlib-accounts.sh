#!/usr/bin/env bash
# Manage a pool of Z-Library account sessions for quota rotation.
# zlib keeps a single session at ~/.config/zlib/session.json; this script
# swaps saved per-account sessions in and out of that slot.
#
# Usage:
#   zlib-accounts.sh save <label>                 snapshot the current login as <label>
#   zlib-accounts.sh add <label> <email> <pass>   log in and snapshot as <label>
#   zlib-accounts.sh use <label>                  restore <label> and verify with profile
#   zlib-accounts.sh next                         switch to a RANDOM other account after jitter
#   zlib-accounts.sh list                         list saved accounts
#   zlib-accounts.sh status                       show the active account and quota
#   zlib-accounts.sh quota                        print only daily_remaining of active account
set -euo pipefail

ZLIB_DIR="${ZLIB_CONFIG_DIR:-$HOME/.config/zlib}"
POOL="$ZLIB_DIR/accounts"
SESSION="$ZLIB_DIR/session.json"
LABEL_RE='^[A-Za-z0-9_-]+$'

need_label() {
  [[ "${1:-}" =~ $LABEL_RE ]] || { echo "invalid label: '${1:-}' (use letters, digits, - or _)" >&2; exit 2; }
}

cmd_save() {
  need_label "$1"
  [[ -f "$SESSION" ]] || { echo "no active session at $SESSION" >&2; exit 1; }
  mkdir -p "$POOL"
  cp "$SESSION" "$POOL/$1.json"
  echo "saved session as '$1'"
}

cmd_add() {
  local label="$1" email="$2" pass="$3"
  need_label "$label"
  mkdir -p "$POOL"
  # Login updates session.json and the saved domain in .env.
  zlib login --email "$email" --password "$pass"
  cp "$SESSION" "$POOL/$label.json"
  echo "added account '$label'"
}

cmd_use() {
  need_label "$1"
  local f="$POOL/$1.json"
  [[ -f "$f" ]] || { echo "no saved account '$1' (have: $(cmd_list_names))" >&2; exit 1; }
  cp "$f" "$SESSION"
  # Verify the session still works and report quota.
  zlib profile --json
}

cmd_sum() { md5sum "$1" | cut -d' ' -f1; }

# Pick a random account other than the currently active one, pause a random
# 20-90 s (human-like jitter), then switch and verify. Avoids fixed-order
# rotation, which is a multi-accounting signal.
cmd_next() {
  [[ -d "$POOL" ]] || { echo "account pool is empty" >&2; exit 1; }
  local cur others=() f label
  cur=$(cmd_sum "$SESSION" 2>/dev/null || echo "")
  for f in "$POOL"/*.json; do
    [[ -f "$f" ]] || continue
    [[ -n "$cur" && "$(cmd_sum "$f")" == "$cur" ]] && continue
    others+=("$(basename "$f" .json)")
  done
  ((${#others[@]})) || { echo "no other saved accounts" >&2; exit 1; }
  label="${others[$((RANDOM % ${#others[@]}))]}"
  local delay=$((20 + RANDOM % 71))
  echo "switching to '$label' in ${delay}s (jitter)..." >&2
  sleep "$delay"
  cmd_use "$label"
}

cmd_list() {
  cmd_list_names
}

cmd_list_names() {
  if [[ -d "$POOL" ]]; then
    find "$POOL" -maxdepth 1 -name '*.json' -printf '%f\n' | sed 's/\.json$//' | sort
  fi
}

cmd_status() {
  zlib profile --json
}

cmd_quota() {
  zlib profile --json
}

case "${1:-}" in
  save)    shift; cmd_save "$@" ;;
  add)     shift; [[ $# -eq 3 ]] || { echo "usage: $0 add <label> <email> <password>" >&2; exit 2; }; cmd_add "$@" ;;
  use)     shift; [[ $# -eq 1 ]] || { echo "usage: $0 use <label>" >&2; exit 2; }; cmd_use "$@" ;;
  next)    cmd_next ;;
  list)    cmd_list ;;
  status)  cmd_status ;;
  quota)   cmd_quota ;;
  *)       sed -n '2,12p' "$0"; exit 2 ;;
esac
