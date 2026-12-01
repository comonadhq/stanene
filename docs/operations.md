# Operations Runbook

This runbook documents Stanene Browser's support channels, opt-in telemetry and crash-report triage, Safe Browsing posture, and security-update target.
Decisions live in [ADR 0005](adr/0005-operations-crash-reports-and-safe-browsing.md) and [ADR 0006](adr/0006-opt-in-posthog-and-sentry.md).

## Contact Mailboxes and Issue Trackers

| Purpose | Primary channel | Fallback |
|---|---|---|
| Support, feedback, and email crash reports | `hello@comonad.co.uk` (wired in `app/src/crash_report.rs`) | [GitHub Issues](https://github.com/vahaah/stanene/issues) |
| Security vulnerabilities | [GitHub Security Advisories](https://github.com/vahaah/stanene/security/advisories/new) | `security@comonad.co.uk` (`.github/SECURITY.md`) |

## Usage Counts (PostHog EU)

Signed releases built for Team `2NXKTJVY86` embed the public PostHog EU project key (`phc_*`) and host (`https://eu.i.posthog.com`) from `xtask/telemetry.json`.

- Nothing sends until the user opts in on Welcome or in Settings.
- Only `installed` and `active_day` events send, with app version, macOS version, CPU architecture, a random per-event `distinct_id`, `$process_person_profile: false`, and `$geoip_disable: true`.
- The PostHog EU project discards IP addresses (`anonymize_ips: true`), disables autocapture, and disables session recording.
- `DO_NOT_TRACK=1` or `defaults write uk.co.comonad.stanene TelemetryDisabled -bool true` disables PostHog and Sentry completely.
- Dev builds, source builds, and forks signed by other teams compile with no keys and send nothing.

## Crash Report Triage (Sentry EU and Mail Fallback)

When a panic or native crash occurs, the next launch shows a recovery card:

- In signed releases (`2NXKTJVY86`), clicking **Send** posts a scrubbed Sentry envelope (`app/src/sentry.rs`) to the EU Sentry project (`comonad / stanene-browser`, server-side IP scrubbing enabled).
- Rust panics include only location, fixed panic cause category, and scrubbed frames (never raw panic message text). macOS `.ips` crashes include exception details, scrubbed frames, and Mach-O image UUIDs and base addresses for symbolication.
- If Sentry delivery fails, or in unconfigured builds, the card falls back to **Report...**, composing an email to `hello@comonad.co.uk` with the local panic log or `.ips` file attached.

To upload archived release dSYMs to Sentry after a local `xtask publish` (before publishing `appcast.xml`):

```sh
SENTRY_AUTH_TOKEN=... scripts/upload-dsyms-sentry.sh <version>
```

The script targets `comonad / stanene-browser`, verifies every UUID in `uuids.txt` against `.dSYM` bundles under `<version>/dSYMs/` via `dwarfdump --uuid`, and defaults personal tokens to `https://de.sentry.io` while letting `sntrys_` org tokens use their embedded URL (overridable via `SENTRY_URL`).
Keep `SENTRY_AUTH_TOKEN` in your local shell only; never commit it to git or GitHub Actions.

To symbolize an emailed macOS `.ips` crash report locally:

```sh
scripts/symbolize-crash.sh /path/to/stanene-browser-YYYY-MM-DD-HHMMSS.ips
```

- `xtask publish` archives matching dSYMs and `uuids.txt` under `~/Library/Application Support/Stanene Browser Releases/<version>/` (overridable via `STANENE_RELEASES_DIR`).
- Rust panic logs (`panic-YYYYMMDD-HHMMSS.log`) already contain the file, line, and backtrace symbols directly.
- For Chromium Embedded Framework native frames, download the matching `cef_binary_*_release_symbols` archive for the `cef_version` pinned in `pins.json`.

## Safe Browsing Posture

Stanene Browser does not query Google Safe Browsing (no Google API key or proxy backend is bundled).
This limit is disclosed in three places that must stay aligned:

1. In-app Settings (`app/src/extensions/settings.html`, under `Phishing and malware`).
2. Public known limits (`website/src/pages/known-limits.astro` and `/#known-issues` in `website/src/pages/index.astro`).
3. Public privacy statement (`website/src/pages/privacy.astro`).

All three recommend `uBlock Origin Lite` and a filtering DNS resolver such as Quad9.

## Security Catch-Up Target

Per bootstrap plan decision D22, once a signed release ships, security catch-ups for Chromium/CEF advisories target a signed release within 72 hours of the patched `cef` crate release.
The automated CEF watch opens bump PRs from `scripts/cef_bump.py`, and release builds follow [docs/release.md](release.md).
