#!/usr/bin/env bash
# Uploads archived release dSYMs for a Stanene Browser version to Sentry.
#
# Usage: SENTRY_AUTH_TOKEN=... scripts/upload-dsyms-sentry.sh <version>
#
# Reads dSYMs archived by `xtask publish` under STANENE_RELEASES_DIR
# (default ~/Library/Application Support/Stanene Browser Releases/<version>/).
# Requires `sentry-cli` and a local `SENTRY_AUTH_TOKEN` environment variable.
set -euo pipefail

version="${1:-}"
if [[ -z "$version" || "$version" == "-h" || "$version" == "--help" ]]; then
  echo "Usage: SENTRY_AUTH_TOKEN=... $0 <version>" >&2
  exit 2
fi

if [[ ! "$version" =~ ^[0-9]+\.[0-9]+\.[0-9]+([.-][0-9A-Za-z]+)*$ ]]; then
  echo "Invalid version: '$version'" >&2
  exit 2
fi

if ! command -v sentry-cli >/dev/null 2>&1; then
  echo "sentry-cli is not installed (brew install getsentry/tools/sentry-cli)" >&2
  exit 1
fi

if [[ -z "${SENTRY_AUTH_TOKEN:-}" ]]; then
  echo "Set SENTRY_AUTH_TOKEN in your local shell; never commit it to git." >&2
  exit 1
fi

RELEASES="${STANENE_RELEASES_DIR:-$HOME/Library/Application Support/Stanene Browser Releases}"
DIR="$RELEASES/$version"
if [[ ! -d "$DIR" ]]; then
  echo "No release folder found at '$DIR'" >&2
  exit 1
fi

ORG="${SENTRY_ORG:-shocking-energy}"
PROJECT="${SENTRY_PROJECT:-stanene-browser}"

exec sentry-cli debug-files upload \
  --org "$ORG" \
  --project "$PROJECT" \
  "$DIR"
