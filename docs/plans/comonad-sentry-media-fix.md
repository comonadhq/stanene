---
plan: comonad-sentry-media-fix
tier: standard
status: active
home: repo
tracker: none
delegate: off
checkpoints: report
owner-gates: [production merge, hosted migration, money, legal, accounts, secrets, client messages, destructive resets]
execute: S1
reviewed: 2026-12-01
---

# Stanene Browser 0.1.7 opens media without crashing and sends opt-in crashes to comonad Sentry

Release `0.1.6` traps on Chromium 158 embedded media permission prompts and points crash reports at `shocking-energy`.
This plan disables embedded permission elements in Alloy tabs and moves Sentry configuration and docs to `comonad`.
It also hardens local dSYM upload tooling and prepares signed release `0.1.7`.

## Context

- Sentry issue `STANENE-BROWSER-1` (`EXC_BREAKPOINT: SIGTRAP`) and the local `0.1.6` `.ips` report trap inside `PermissionRequest::PermissionGranted` (`components/permissions/permission_request.cc:524`) at CEF `+0x641fadc`.
- Chromium `158.0.8127.89` enables `UserMediaElement`, `GeolocationElement`, and `WebAppInstallation` by default.
- Embedded permission elements enter `EmbeddedPermissionPromptFlowModel`, consume `permission_decided_callback_` on first grant, and call `RecreateView` with the same `requests_` vector when macOS needs a second step.
- CEF `libcef/browser/permission_prompt.cc` ignores embedded prompt variants and fires `OnShowPermissionPrompt` again. Answering that prompt in `watch_calls` (`app/src/browser/meeting.rs:146`) runs a null `OnceCallback` and traps.
- Trunk has 4 retired Sentry references across 4 files. Two hold literal `shocking-energy` (`scripts/upload-dsyms-sentry.sh:39`, `docs/operations.md:27`) and two hold its numeric IDs (`xtask/telemetry.json:4`, `docs/adr/0006-opt-in-posthog-and-sentry.md:24`).
- `app/src/sentry.rs` and `xtask/src/telemetry.rs` accept any valid HTTPS public Sentry DSN with zero host restrictions.
- Release `0.1.6` used stock CEF (`cef_build: null` in `0.1.6/release.json`) and archived matching dSYMs under `dSYMs/` (`2E7B98CA-7D33-3544-BB52-E5CE297701CB`), but nobody uploaded them.
- `scripts/upload-dsyms-sentry.sh` scans `"$DIR"` instead of `"$DIR/dSYMs"`, omits `--url` and `--require-all`, has no unit test, and is omitted from `.github/workflows/ci.yml` `shellcheck`.
- Open issue `#20` tracks Chrome `158.0.8127.90` (`age_days: 6`, `escalate: false`) with no upstream `cef` crate bump yet.

## Goal

Goal. Release signed `0.1.7` with `comonad` EU Sentry crash reports, uploaded dSYMs, and no Chromium 158 embedded media prompt crash.
Decision. Is `0.1.7` ready to cut and publish with `comonad` Sentry credentials and the media crash fix?
Done when. Zero retired `shocking-energy` IDs remain outside `docs/plans/`, Alloy disables all 4 PEPC flags with green tests, and `0.1.7` uploads all 3 dSYM UUIDs. Today trunk has 4 retired matches, 0 of 4 features disabled, and `Cargo.toml` at `0.1.6`.

## Scope

- In. Disable `UserMediaElement`, `UserMediaElementLegacy`, `GeolocationElement`, and `WebAppInstallation` via one pure helper in `crates/gpui-cef` with unit and live CDP smoke checks.
- In. Replace `shocking-energy` with the owner-supplied `comonad` EU public Sentry DSN in `xtask/telemetry.json` and enforce EU `comonad` validation in `xtask/src/telemetry.rs`.
- In. Harden `scripts/upload-dsyms-sentry.sh` (`comonad`, `"$DIR/dSYMs"`, `--url`, `--id`, `--require-all`), add stubbed Python tests and CI lint coverage, and print the command in `xtask/src/releases.rs`.
- In. Amend and index ADR `0006`, update operations and release docs, and fix stale telemetry and PostHog crash copy across `AGENTS.md`, `xtask/src/bundle.rs`, `app/src/browser/session.rs`, and `website/`.
- In. Bump workspace version to `0.1.7`, merge S1, verify a pre-publish signed media call build, publish `0.1.7`, and upload dSYMs in S2.
- Out. Deferring `page.answer_permission` off the GPUI `App` borrow in `app/src/browser/meeting.rs` and `app/src/browser/share.rs` (tracked in plan drafts).
- Out. Waiting for upstream CEF `158.0.8127.90` for issue `#20` or patching CEF C++ sources.
- Out. Adding `sentry-native`, Crashpad, or any repository secret in git or GitHub Actions.

## Decisions

| # | Kind | Decision | Rejected | Door | Settled | Record |
|---|---|---|---|---|---|---|
| D1 | goal | Standard plan `comonad-sentry-media-fix` ships the media fix, `comonad` Sentry switch, and `0.1.7` bump in one PR, then cuts `0.1.7` locally ahead of `#20` | Quick chat plan, separate bump PR, or waiting for `#20` | two-way | user R1 | plan |
| D2 | tech | Disable `UserMediaElement`, `UserMediaElementLegacy`, `GeolocationElement`, and `WebAppInstallation` in `handlers.rs` via a pure helper and defer `watch_calls` borrow cleanup | Also deferring `answer_permission` in `meeting.rs` and `share.rs` in this PR | two-way | user R1 | plan |
| D3 | decision | Use EU Sentry (`ingest.de.sentry.io`) under org `comonad` and project `stanene-browser` with `scrubIPAddresses` and `dataScrubber` enabled | Moving crash residency to US Sentry (`ingest.us.sentry.io`) | two-way | user R1 | ADR 0006 D2 |
| D4 | rule | Embed the owner-supplied public `comonad` EU Sentry DSN in `xtask/telemetry.json` with zero repo secrets and keep `SENTRY_AUTH_TOKEN` local only | Shipping `0.1.7` on `shocking-energy` or storing tokens in git | two-way | user R1 | ADR 0006 D3 |
| D5 | tech | Point `scripts/upload-dsyms-sentry.sh` at `comonad` and `"$DIR/dSYMs"`, validate `uuids.txt` with `--require-all`, add stubbed tests, and lint in CI | Scanning `"$DIR"` without empty-dir guards, tests, or `shellcheck` | two-way | user R1 | plan |
| D6 | tech | Print `scripts/upload-dsyms-sentry.sh` in `xtask/src/releases.rs` (preserving `STANENE_RELEASES_DIR` when custom) and document it in `docs/release.md` | Relying on manual memory after `xtask publish` | two-way | user R1 | plan |
| D7 | rule | Index ADR `0006` in `docs/adr/README.md`, amend ADR `0006` for `comonad`, and update stale PostHog crash copy in app, docs, and website | Leaving contradictory PostHog crash copy in app, docs, and site | two-way | user R1 | plan |
| D8 | tech | Pass top-level `--url https://de.sentry.io` in `scripts/upload-dsyms-sentry.sh` for personal tokens, omit `--url` for `sntrys_` org tokens (which embed their URL in `sentry-cli 2.31.0`), and honor explicit `SENTRY_URL` | Unconditionally passing `--url` and tripping `sentry-cli` URL-conflict errors on `sntrys_` org tokens | two-way | user R2 | plan |
| D9 | tech | Build `0.1.7` with stock CEF (`--allow-stock-cef`), matching `0.1.6/release.json` (`cef_build: null`) because no local codec CEF build exists | Blocking `0.1.7` on a 3-hour local codec CEF build | two-way | user R2 | plan |
| D10 | rule | Keep the deferred `watch_calls` and `share.rs` borrow cleanup in `astack plan draft` and file a GitHub issue only on owner request | Auto-creating tracker issues when `tracker: none` | two-way | user R2 | plan |
| D11 | rule | Update extra stale telemetry lines in `AGENTS.md:11`, `xtask/src/bundle.rs:68`, and `docs/release.md:436` (`Telemetry: off`) in Step 3 | Leaving known stale telemetry lines beside changed docs | two-way | user R2 | plan |
| D12 | tech | Use four verification seams (`gpui-cef` pure feature-merge tests, `smoke_test.py` PEPC CDP check + `test_smoke_test.py`, `xtask` EU DSN and instructions tests, stubbed `test_upload_dsyms_sentry.py` + `shellcheck`) | Relying only on manual checks or skipping live Chromium 158 PEPC proof | two-way | user R2 | plan |
| D13 | goal | Verify published GitHub Release `v0.1.7` and `/updates/appcast.xml` in S2 before deleting the plan | Stopping S2 after local publish without release and feed checks | two-way | user R2 | plan |
| D14 | decision | Use verified `comonad / stanene-browser` EU DSN (`o4512322505080832.ingest.de.sentry.io/4512525621788752` in `xtask/telemetry.json`) with `scrubIPAddresses`, `dataScrubber`, and `dataScrubberDefaults` verified on | Leaving DSN unset or scrubbers disabled | two-way | user R2 | ADR 0006 D2 |

## Domain and effects

```domain
context ReleaseAndPermissions
agg  BrowserLaunchConfig @ crates/gpui-cef/src/platform/cef/handlers.rs: FeatureList, Configure -> SwitchesApplied
agg  TelemetryConfig @ xtask/src/telemetry.rs: PublicKeys, Validate -> BuildEnvReady
inv  I1 BrowserLaunchConfig: Alloy command line preserves CEF disable-features and disables MacAppCodeSignClone, SuppressFullscreenFromUnfocusedView, FedCm, UserMediaElement, UserMediaElementLegacy, GeolocationElement, and WebAppInstallation
inv  I2 TelemetryConfig: xtask/telemetry.json holds public comonad EU Sentry DSN and team 2NXKTJVY86 with zero secret credentials and zero retired shocking-energy IDs or keys
cap  CommandLine [env] @ crates/gpui-cef/src/platform/cef/devtools_pipe.rs: disable_features(write)
cap  TelemetryJson [fs-read] @ xtask/src/telemetry.rs: load(read)
cap  DsymUpload [spawn, network] @ scripts/upload-dsyms-sentry.sh: upload(write)
step merge_features : FeatureList -> FeatureList
step validate_telemetry : PublicKeys -> Eff<never, TelemetryError, BuildEnvReady>
flow configure_alloy = merge_features
flow prepare_release = validate_telemetry
law  L1 I1 merge_features is idempotent, preserves AperitifHelpers and existing Alloy flags, and includes all four embedded permission element flags   check: prop alloy-disabled-features
law  L2 I2 validate_telemetry rejects secret DSNs and missing team_id while checked-in config tests require comonad EU DSN on ingest.de.sentry.io and team parity   check: prop comonad-telemetry-validation
rung R2
```

## Sessions

### S1 One PR disables embedded permission elements, switches Sentry to comonad, and bumps version to 0.1.7

State. now
Depends on. None.
Exit.
- Given Alloy command-line setup, when switches apply once or twice, then `--disable-features` keeps `AperitifHelpers`, existing Alloy flags, and all 4 PEPC flags idempotently. [criterion:MEDIA-1] [criterion:MEDIA-2]
- Given a secure-context CDP tab, when checking embedded permission APIs, then `<usermedia>`, `<geolocation>`, and `<permission>` are `HTMLUnknownElement` and `'install' in navigator` is `false`. [criterion:MEDIA-3]
- Given files outside `docs/plans/`, when checking Sentry config, then 0 retired `shocking-energy` IDs exist and `telemetry.rs` enforces EU `comonad` DSN and team parity. [criterion:SENTRY-1] [criterion:SENTRY-2]
- Given `upload-dsyms-sentry.sh`, when stubbed `sentry-cli` runs, then uploads target `$DIR/dSYMs` with `--id`, `--require-all`, and EU `--url` for personal tokens or explicit `SENTRY_URL`, failing on empty `dSYMs/`. [criterion:DSYM-1] [criterion:DSYM-2]
- Given `xtask/src/releases.rs`, when formatting default and custom `version_dir` output, then feed stays last and custom `STANENE_RELEASES_DIR` prefixes the upload command. [criterion:DSYM-3]
- Given `Cargo.toml`, docs, and `website/`, when all gates run, then version is `0.1.7`, ADR `0006` is indexed and amended, and checks pass. [criterion:REL-1]
Proof. `python3 -I scripts/name_gate.py && python3 -I scripts/check_pins.py && python3 -I -m unittest discover -s scripts -p 'test_*.py' && shellcheck -x scripts/upload-dsyms-sentry.sh && cargo fmt --check && cargo clippy --workspace --all-targets --locked -- -D warnings && cargo test --workspace --locked && RUSTDOCFLAGS='-D warnings' cargo doc -p gpui-cef --no-deps --locked && gitleaks git --redact --config .gitleaks.toml && npm --prefix website run check && npm --prefix website run build`
Baseline. Trunk has 4 retired Sentry matches (2 literal, 2 numeric IDs) and 0 of 4 PEPC flags disabled. `Cargo.toml` is `0.1.6`, and `upload-dsyms-sentry.sh` is untested and unlinted.

| # | Step | Wave | Lane | Files | Covers | Exit | Proof | Checkpoint |
|---|---|---|---|---|---|---|---|---|
| 1 | Disable Chromium 158 embedded permission element features via pure helper and add unit and CDP smoke checks | W1 | a | crates/gpui-cef/src/platform/cef/handlers.rs#command-line, crates/gpui-cef/src/platform/cef/devtools_pipe.rs#disable-features, scripts/smoke_test.py#pepc, scripts/test_smoke_test.py | D1, D2 | Unit tests verify idempotent merge with `AperitifHelpers`, existing Alloy flags, and all 4 PEPC flags; smoke check passes on secure context after failing on `0.1.6` [criterion:MEDIA-1] [criterion:MEDIA-2] [criterion:MEDIA-3] | `cargo test -p gpui-cef --locked && python3 -I -m unittest scripts.test_smoke_test` | report |
| 2 | Switch Sentry DSN and dSYM upload tooling to `comonad`, add stub tests, CI lint, and post-publish output | W1 | b | xtask/telemetry.json, xtask/src/telemetry.rs, scripts/upload-dsyms-sentry.sh, scripts/test_upload_dsyms_sentry.py, .github/workflows/ci.yml, xtask/src/releases.rs#instructions | D3, D4, D5, D6, D8 | `xtask` tests enforce EU `comonad` DSN and custom `STANENE_RELEASES_DIR` instructions; stubbed Python tests and `shellcheck` pass on `upload-dsyms-sentry.sh` [criterion:SENTRY-1] [criterion:SENTRY-2] [criterion:DSYM-1] [criterion:DSYM-2] [criterion:DSYM-3] | `cargo test -p xtask --locked && python3 -I -m unittest scripts.test_upload_dsyms_sentry && shellcheck -x scripts/upload-dsyms-sentry.sh` | report |
| 3 | Amend and index ADR `0006`, update operations and release docs, and fix stale telemetry and PostHog copy | W1 | c | docs/adr/0006-opt-in-posthog-and-sentry.md, docs/adr/README.md, docs/operations.md, docs/release.md, AGENTS.md, xtask/src/bundle.rs#telemetry-doc, app/src/browser/session.rs#crash-copy, website/src/pages/known-limits.astro, website/src/pages/index.astro | D3, D6, D7, D11 | Zero retired Sentry strings remain outside `docs/plans/`, ADR `0006` is indexed and amended for `comonad`, and website check and build exit 0 [criterion:SENTRY-1] [criterion:REL-1] | `npm --prefix website run check && npm --prefix website run build && cargo test -p xtask --locked` | report |
| 4 | Bump workspace version to `0.1.7`, run live smoke test in temp `HOME`, and pass all repo gates | W2 | integrator | Cargo.toml, Cargo.lock | D1, D4, D5, D6, D7 | Workspace version is `0.1.7`, rustdoc, gitleaks, Rust, Python, shellcheck, name-gate, and website gates exit 0, and live smoke passes [criterion:MEDIA-3] [criterion:REL-1] | `cargo test --workspace --locked && RUSTDOCFLAGS='-D warnings' cargo doc -p gpui-cef --no-deps --locked && python3 -I scripts/name_gate.py` | report |

### S2 Local signed 0.1.7 verification, publish, and comonad dSYM upload

State. next
Depends on. S1
Exit.
- Given `0.1.7` on `main`, when `just release-signed --allow-stock-cef` runs first, then `strings` shows the `comonad` DSN and a real call passes fresh and remembered states. [criterion:PUB-4] [criterion:PUB-5]
- Given pre-publish media verification passes, when `just publish --allow-stock-cef` runs on Team `2NXKTJVY86`, then the release archives `0.1.7/dSYMs/` and `0.1.7/uuids.txt` cleanly. [criterion:PUB-1]
- Given archived `0.1.7/dSYMs/` and a local `SENTRY_AUTH_TOKEN`, when `scripts/upload-dsyms-sentry.sh 0.1.7` runs, then `sentry-cli` exits 0 with `--require-all` across all 3 UUIDs in `comonad / stanene-browser`. [criterion:PUB-2]
- Given uploaded dSYMs and published GitHub Release `v0.1.7`, when checking `/updates/appcast.xml` and Sentry scrubbers, then both match `0.1.7` and the plan deletes. [criterion:PUB-3]
Proof. `cargo run -p xtask -- release --signed --allow-stock-cef && cargo run -p xtask -- publish --allow-stock-cef && scripts/upload-dsyms-sentry.sh 0.1.7`

## How each step runs

- Step 1 through Step 4 land on one S1 branch and open one PR against `main`.
- Step 2 and Step 3 embed verified `comonad / stanene-browser` EU DSN `o4512322505080832` / `4512525621788752` (`D14`).
- Live smoke tests and pre-publish media checks always run with a temporary `HOME`, never against `~/Library/Application Support/Stanene Browser`.
- S2 runs locally on the owner's Mac after S1 merges because signing, notarization, Sparkle feed upload, and `SENTRY_AUTH_TOKEN` are owner gates.
- If a pre-publish check fails after `0.1.7/release.json` already exists, bump to `0.1.8` instead of editing an archived release directory.

## Proof

- All workspace Rust, rustdoc, Python, shellcheck, gitleaks, name-gate, and website checks exit 0 on the S1 PR branch.
- Live `scripts/smoke_test.py` fails the new embedded-permission-element check on `0.1.6` (positive control) and passes on the `0.1.7` dev bundle in a temporary `HOME`.
- Pre-publish signed `0.1.7` embeds the `comonad` EU DSN, passes fresh and remembered media calls, publishes cleanly, and uploads all 3 dSYM UUIDs via `scripts/upload-dsyms-sentry.sh 0.1.7`.

## Premises

- Disabling `UserMediaElement`, `UserMediaElementLegacy`, `GeolocationElement`, and `WebAppInstallation` prevents `ShouldCurrentRequestUsePermissionElementSecondaryUI` from returning true on web pages (including `<permission>` and Origin Trials). A live Chromium 158 page still exposing `<usermedia>`, `<geolocation>`, `<permission>`, or `navigator.install` falsifies this premise.
- Web sites such as Google Meet fall back to standard `navigator.mediaDevices.getUserMedia` when `<usermedia>` is disabled. A call page failing to request media when `<usermedia>` is absent falsifies this premise.
- The `comonad / stanene-browser` EU Sentry project enables `scrubIPAddresses` and `dataScrubber` before `0.1.7` ships. Checking project settings before S2 publish with either toggle off falsifies this premise.

## Risks

- Disabling Chromium features is an Alloy workaround for CEF `libcef/browser/permission_prompt.cc` ignoring `EmbeddedPermissionPromptFlowModel` variants. Future Chromium versions may rename or remove those flags, so the live CDP smoke check (`MEDIA-3`) guards every engine bump.
- `scripts/smoke_test.py` checks DOM and API absence of embedded permission elements rather than live WebRTC hardware. Running the pre-publish real call check (`PUB-5`) in both fresh and remembered `site-permissions.json` states covers the hardware and `watch_calls` paths.
- Changing `xtask/telemetry.json` and `.github/workflows/ci.yml` triggers macOS, release-smoke, `actionlint`, and `zizmor` CI checks.

## Gates

- exhaust the design space. n/a. Fix uses one pure feature-merge helper inside `crates/gpui-cef` and edits existing Sentry config, script, and doc files with no new module, seam, or schema.

## Unresolved questions

None.
