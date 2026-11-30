#!/usr/bin/env bash
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
site_root="$(cd "$here/.." && pwd)"
if [[ -n "${1:-}" ]]; then
  if [[ "$1" = /* ]]; then
    out="$1"
  else
    out="$PWD/$1"
  fi
else
  out="$site_root/public/og.png"
fi
port="${STANENE_OG_PORT:-4398}"
python3 -m http.server "$port" --bind 127.0.0.1 --directory "$site_root" >/dev/null 2>&1 &
server=$!
trap 'kill "$server" 2>/dev/null || true' EXIT
page="http://127.0.0.1:$port/og/og.html"
curl -fsS -o /dev/null --retry 20 --retry-delay 1 --retry-connrefused "$page"

chrome="${CHROME_BIN:-}"
if [[ -z "$chrome" ]]; then
  for candidate in \
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" \
    "$(command -v google-chrome 2>/dev/null || true)" \
    "$(command -v chromium 2>/dev/null || true)" \
    "$(command -v chromium-browser 2>/dev/null || true)"; do
    if [[ -n "$candidate" && -x "$candidate" ]]; then
      chrome="$candidate"
      break
    fi
  done
fi
[[ -n "$chrome" ]] || { echo "error: Chrome or Chromium not found" >&2; exit 1; }

"$chrome" --headless=new --disable-gpu --no-sandbox --hide-scrollbars \
  --force-device-scale-factor=1 --window-size=1200,630 \
  --virtual-time-budget=4000 --screenshot="$out" "$page" >/dev/null 2>&1
echo "$out"
