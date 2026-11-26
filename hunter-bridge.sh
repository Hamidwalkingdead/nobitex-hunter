#!/data/data/com.termux/files/usr/bin/bash
set -euo pipefail

REPO_URL="https://github.com/Hamidwalkingdead/nobitex-hunter.git"
HOME_DIR="$HOME"
WORK_DIR="$HOME/nobitex-hunter-bridge"
BOT="$HOME/nobitex_hunter_paper.py"
STATE="$HOME/nobitex_hunter/state.json"
TRADES="$HOME/nobitex_hunter/trades.csv"
STAMP="$(date +%Y%m%d-%H%M%S)"

usage() {
  echo "Usage: bash hunter-bridge.sh {setup|push|pull|status}"
}

need_git() {
  command -v git >/dev/null 2>&1 || { echo "git نصب نیست؛ اجرا کن: pkg install git"; exit 1; }
}

setup() {
  need_git
  if [ ! -d "$WORK_DIR/.git" ]; then
    git clone "$REPO_URL" "$WORK_DIR"
  else
    git -C "$WORK_DIR" pull --ff-only
  fi
  echo "Bridge directory: $WORK_DIR"
}

push_files() {
  [ -f "$BOT" ] || { echo "فایل ربات پیدا نشد: $BOT"; exit 1; }
  [ -f "$STATE" ] || { echo "فایل وضعیت پیدا نشد: $STATE"; exit 1; }
  [ -f "$TRADES" ] || { echo "تاریخچه معاملات پیدا نشد: $TRADES"; exit 1; }
  mkdir -p "$WORK_DIR/nobitex_hunter"
  cp "$BOT" "$WORK_DIR/nobitex_hunter_paper.py"
  cp "$STATE" "$WORK_DIR/nobitex_hunter/state.json"
  cp "$TRADES" "$WORK_DIR/nobitex_hunter/trades.csv"
  git -C "$WORK_DIR" add nobitex_hunter_paper.py nobitex_hunter/state.json nobitex_hunter/trades.csv
  if git -C "$WORK_DIR" diff --cached --quiet; then
    echo "No changes to upload."
    return
  fi
  git -C "$WORK_DIR" -c user.name="Termux Bridge" -c user.email="termux-bridge@users.noreply.github.com" commit -m "Backup paper bot files $STAMP"
  git -C "$WORK_DIR" push origin main
  echo "Upload completed."
}

pull_source() {
  git -C "$WORK_DIR" pull --ff-only
  [ -f "$WORK_DIR/nobitex_hunter_paper.py" ] || { echo "نسخه ربات در مخزن پیدا نشد."; exit 1; }
  mkdir -p "$HOME/nobitex_hunter/backups"
  [ ! -f "$BOT" ] || cp "$BOT" "$HOME/nobitex_hunter/backups/nobitex_hunter_paper-$STAMP.py"
  cp "$WORK_DIR/nobitex_hunter_paper.py" "$BOT"
  python -m py_compile "$BOT"
  echo "Source updated; local state.json and trades.csv were left untouched."
}

need_git
case "${1:-}" in
  setup) setup ;;
  push) [ -d "$WORK_DIR/.git" ] || setup; git -C "$WORK_DIR" pull --ff-only; push_files ;;
  pull) [ -d "$WORK_DIR/.git" ] || setup; pull_source ;;
  status) [ -d "$WORK_DIR/.git" ] || setup; git -C "$WORK_DIR" status --short --branch; git -C "$WORK_DIR" log -1 --oneline ;;
  *) usage; exit 2 ;;
esac
