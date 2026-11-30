# Operations Runbook

This runbook documents Stanene Browser's support channels, crash-report triage, Safe Browsing posture, and security-update target.
Decisions live in [ADR 0005](adr/0005-operations-crash-reports-and-safe-browsing.md).

## Contact Mailboxes and Issue Trackers

| Purpose | Primary channel | Fallback |
|---|---|---|
| Support, feedback, and crash reports | `hello@comonad.co.uk` (wired in `app/src/crash_report.rs`) | [GitHub Issues](https://github.com/vahaah/stanene/issues) |
| Security vulnerabilities | [GitHub Security Advisories](https://github.com/vahaah/stanene/security/advisories/new) | `security@comonad.co.uk` (`.github/SECURITY.md`) |

## Crash Report Triage

Stanene Browser runs with zero background telemetry (`xtask/telemetry.json` stays empty).
When a panic or native crash occurs, the next launch shows a recovery card with `Report...`, which composes an email to `hello@comonad.co.uk` with the panic log or macOS `.ips` report attached so the user can inspect it before sending.

To symbolize an incoming macOS `.ips` crash report locally:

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
