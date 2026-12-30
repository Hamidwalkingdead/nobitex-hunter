#!/data/data/com.termux/files/usr/bin/bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")" && pwd)"
CONFIG="$HOME/.config/nobitex-hunter"
TOKEN_FILE="$CONFIG/token"
mkdir -p "$CONFIG"
chmod 700 "$CONFIG"

if [ ! -s "$TOKEN_FILE" ]; then
  printf "توکن API نوبیتکس (فقط مجوز معامله؛ بدون برداشت) را وارد کن: "
  stty -echo
  read -r TOKEN
  stty echo
  printf "\n"
  if [ -z "$TOKEN" ]; then echo "توکن خالی است؛ اجرا لغو شد."; exit 1; fi
  printf "%s" "$TOKEN" > "$TOKEN_FILE"
  chmod 600 "$TOKEN_FILE"
fi

export NOBITEX_TOKEN="$(cat "$TOKEN_FILE")"
if [ -z "$NOBITEX_TOKEN" ]; then echo "توکن معتبر نیست."; exit 1; fi

echo
echo "هشدار: اجرای بعدی سفارش واقعی خرید/فروش اسپات ارسال می‌کند."
echo "برداشت، انتقال و معاملات تعهدی در این ربات وجود ندارد."
printf "برای فعال‌سازی واقعی دقیقاً START-LIVE را وارد کن: "
read -r CONFIRM
if [ "$CONFIRM" != "START-LIVE" ]; then
  echo "حالت واقعی فعال نشد."
  unset NOBITEX_TOKEN
  exit 0
fi

export NOBITEX_LIVE_TRADING=YES
export NOBITEX_TRADE_SIZE_RLS="${NOBITEX_TRADE_SIZE_RLS:-10000000}"
export NOBITEX_MAX_OPEN="${NOBITEX_MAX_OPEN:-5}"
if command -v termux-wake-lock >/dev/null 2>&1; then termux-wake-lock; fi
exec python "$ROOT/live_runner.py"
