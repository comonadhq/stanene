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
DSYMS_DIR="$DIR/dSYMs"
UUIDS_FILE="$DIR/uuids.txt"
if [[ ! -d "$DIR" ]]; then
  echo "No release folder found at '$DIR'" >&2
  exit 1
fi
if [[ ! -d "$DSYMS_DIR" ]]; then
  echo "No dSYMs folder found at '$DSYMS_DIR'" >&2
  exit 1
fi

shopt -s nullglob
dsym_bundles=("$DSYMS_DIR"/*.dSYM)
shopt -u nullglob
dsym_dirs=()
for bundle in ${dsym_bundles[@]+"${dsym_bundles[@]}"}; do
  if [[ -d "$bundle" ]]; then
    dsym_dirs+=("$bundle")
  fi
done
if [[ "${#dsym_dirs[@]}" -eq 0 ]]; then
  echo "No .dSYM bundles found under '$DSYMS_DIR'" >&2
  exit 1
fi

if [[ ! -f "$UUIDS_FILE" ]]; then
  echo "No uuids.txt found at '$UUIDS_FILE'" >&2
  exit 1
fi

uuids=()
id_args=()
while IFS=$' \t\r' read -r uuid _rest || [[ -n "$uuid" ]]; do
  [[ -z "$uuid" ]] && continue
  if [[ ! "$uuid" =~ ^[0-9A-Fa-f]{8}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{12}$ ]]; then
    echo "Invalid UUID '$uuid' in '$UUIDS_FILE'" >&2
    exit 1
  fi
  uuids+=("$uuid")
  id_args+=(--id "$uuid")
done < "$UUIDS_FILE"

if [[ "${#id_args[@]}" -eq 0 ]]; then
  echo "No debug UUIDs listed in '$UUIDS_FILE'" >&2
  exit 1
fi

# sentry-cli 2.x --require-all false-fails on Mach-O dSYM debug companions.
if command -v dwarfdump >/dev/null 2>&1; then
  found_uuids="$(dwarfdump --uuid "${dsym_dirs[@]}" | tr '[:lower:]' '[:upper:]')"
  for uuid in "${uuids[@]}"; do
    upper_uuid="$(printf '%s' "$uuid" | tr '[:lower:]' '[:upper:]')"
    if [[ "$found_uuids" != *"UUID: $upper_uuid "* ]]; then
      echo "Missing dSYM for UUID '$uuid' under '$DSYMS_DIR'" >&2
      exit 1
    fi
  done
fi

ORG="${SENTRY_ORG:-comonad}"
PROJECT="${SENTRY_PROJECT:-stanene-browser}"

# Org tokens (`sntrys_`) embed their Sentry URL and fail if `--url` disagrees.
url_args=()
if [[ -n "${SENTRY_URL:-}" ]]; then
  url_args=(--url "$SENTRY_URL")
elif [[ "$SENTRY_AUTH_TOKEN" != sntrys_* ]]; then
  url_args=(--url "https://de.sentry.io")
fi

exec sentry-cli ${url_args[@]+"${url_args[@]}"} debug-files upload \
  --org "$ORG" \
  --project "$PROJECT" \
  "${id_args[@]}" \
  "$DSYMS_DIR"
