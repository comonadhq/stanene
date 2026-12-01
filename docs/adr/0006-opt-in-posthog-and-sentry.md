# 0006. Opt-in EU PostHog usage counts and opt-in EU Sentry crash reports

Status: Accepted
Date: 2026-11-30
Amended: 2026-12-01 (switched EU Sentry project in D2 to `comonad / stanene-browser`)
Supersedes: none
Amends: 0005 (D1)

## Context

ADR 0005 left `xtask/telemetry.json` empty and routed crash reports only through user-composed email to `hello@comonad.co.uk`.
Signed releases need anonymous opt-in install and daily-active counts and structured, symbolicable crash reports while keeping zero repository secrets and preserving user consent before any data leaves the Mac.

## Decisions

### D1. Anonymous opt-in usage counts go to EU PostHog

Signed releases built for Apple Developer Team `2NXKTJVY86` embed the public PostHog EU project key (`phc_*`) and ingest host (`https://eu.i.posthog.com`) from `xtask/telemetry.json`.
`app/src/telemetry.rs` sends only `installed` and `active_day` events after the user opts in.
Each event uses a fresh random `distinct_id`, sets `$process_person_profile: false` and `$geoip_disable: true`, and carries only app version, macOS version, and CPU architecture.
The PostHog EU project discards client IP addresses (`anonymize_ips: true`), disables autocapture, and disables session recording.

### D2. Opt-in crash reports go to EU Sentry through `ureq`

Signed releases built for Team `2NXKTJVY86` embed the public Sentry EU client DSN (`https://<public_key>@o4512322505080832.ingest.de.sentry.io/4512525621788752`, org `comonad`, project `stanene-browser`) from `xtask/telemetry.json`.
`app/src/sentry.rs` sends a Sentry envelope through `ureq` only when the user clicks `Send` on the next-launch recovery card, with no native C++ Crashpad dependency.
Rust panic reports carry scrubbed location, fixed panic cause category, and frames without raw panic messages; macOS `.ips` reports carry exception metadata, scrubbed frames, and Mach-O `debug_meta.images` (UUID, base address, size, image basename) for server-side symbolication.
The Sentry project enables server-side IP scrubbing (`scrubIPAddresses: true`) and default data scrubbing (`dataScrubber: true`, `dataScrubberDefaults: true`).
If Sentry delivery fails, or in unconfigured/dev/fork builds, the recovery card falls back to email compose (`hello@comonad.co.uk`).

### D3. Zero repository secrets and local-only dSYM upload

Only public client ingest identifiers (`phc_*` and public Sentry DSN without any secret component) live in `xtask/telemetry.json`.
`xtask/src/telemetry.rs` refuses personal PostHog keys (`phx_*`) and legacy secret Sentry DSNs (`key:secret@`), and strips all ingest values from dev, unsigned, and third-party fork builds.
`DO_NOT_TRACK=1` or `defaults write uk.co.comonad.stanene TelemetryDisabled -bool true` turns off both PostHog and Sentry before any prompt appears.
Maintainers upload archived release dSYMs to Sentry locally via `scripts/upload-dsyms-sentry.sh` using a local `SENTRY_AUTH_TOKEN` environment variable that is never stored in git or GitHub Actions.

## Domain and effects

Terms. none

Affects `xtask/telemetry.json`, `xtask/src/telemetry.rs`, `xtask/src/bundle.rs`, `app/src/telemetry.rs`, `app/src/crash.rs`, `app/src/sentry.rs`, `app/src/browser/session.rs`, `scripts/upload-dsyms-sentry.sh`, `docs/operations.md`, and `website/src/pages/privacy.astro`.

## Consequences

- Maintainers gain anonymous opt-in install/daily counts in EU PostHog and structured, symbolicable opt-in crash reports in EU Sentry on free tiers with zero repository secrets.
- No telemetry or crash data leaves the Mac without explicit user consent, and no browsing history, URLs, IP addresses, or persistent device IDs are collected.
- Dev builds, builds from source, and third-party forks compile with no ingest keys and make zero telemetry requests.
- Email crash reports (`hello@comonad.co.uk`) and local symbolization (`scripts/symbolize-crash.sh`) remain supported fallbacks.

## Alternatives considered

- Embedding `sentry-native` / Crashpad for automatic background crash uploads. Rejected to avoid native C++ Crashpad build complexity alongside CEF and to preserve explicit per-crash user consent on next launch.
- Sending crash summaries to PostHog. Rejected because Sentry supports Mach-O UUID and frame address symbolication against release dSYMs.
