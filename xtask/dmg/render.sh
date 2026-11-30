#!/usr/bin/env bash
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
root="$(cd "$here/../.." && pwd)"
cleanup_work=0
if [[ -n "${1:-}" ]]; then
  work="$1"
else
  work="$(mktemp -d)"
  cleanup_work=1
fi
port="${STANENE_RENDER_PORT:-4397}"
python3 -m http.server "$port" --bind 127.0.0.1 --directory "$root" >/dev/null 2>&1 &
server=$!
cleanup() {
  kill "$server" 2>/dev/null || true
  if [[ "$cleanup_work" -eq 1 ]]; then
    rm -rf "$work"
  fi
}
trap cleanup EXIT
page="http://127.0.0.1:$port/xtask/dmg/background.html"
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
if ! command -v sips >/dev/null || ! command -v tiffutil >/dev/null; then
  echo "error: sips and tiffutil are required on macOS to build background.tiff" >&2
  exit 1
fi

for scale in 1 2; do
  "$chrome" --headless=new --disable-gpu --no-sandbox --hide-scrollbars \
    --force-device-scale-factor="$scale" --window-size=660,400 \
    --virtual-time-budget=4000 --screenshot="$work/background@${scale}x.png" \
    "$page" >/dev/null 2>&1
done

sips -s dpiWidth 144 -s dpiHeight 144 "$work/background@2x.png" >/dev/null
tiffutil -cathidpicheck "$work/background@1x.png" "$work/background@2x.png" -out "$here/background.tiff" >/dev/null 2>&1
echo "$here/background.tiff"
