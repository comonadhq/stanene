# 0005. Operations use opt-in mail crash reports, no Safe Browsing service, and Comonad mail

Status: Accepted (D1 amended by ADR 0006)
Date: 2026-11-30
Supersedes: none
Amends: none

## Context

After D9 stripped upstream telemetry keys, Stanene Browser ships with zero telemetry endpoints and zero repository secrets (D2, D27).
Users still need a clear way to report crashes and bugs, an honest statement on phishing and malware protection, and a working support address on `comonad.co.uk` (D6).
Help menu `Known Issues` opens `https://stanene.comonad.co.uk/#known-issues`, and `app/src/crash_report.rs` composes crash and feedback mail to `hello@comonad.co.uk`.

## Decisions

### D1. Crash reports stay opt-in mail with local dSYM symbolization

Stanene Browser runs no third-party crash or analytics service (`xtask/telemetry.json` stays empty).
After a panic or unexpected exit, the recovery card offers `Report...`, which opens macOS Mail (or `mailto:` plus Finder reveal) to `hello@comonad.co.uk` with the panic log or `.ips` file attached so the user reviews every byte before sending.
Release builds retain matching dSYMs and `uuids.txt` under `~/Library/Application Support/Stanene Browser Releases/`, and maintainers symbolize incoming `.ips` reports locally with `scripts/symbolize-crash.sh`.

### D2. Google Safe Browsing stays off with explicit disclosure and local alternatives

Stanene Browser does not ship a Google Safe Browsing API key or proxy service.
Settings (`Phishing and malware`), `/known-limits`, and `/privacy` state clearly that pages are not checked against Google Safe Browsing and recommend `uBlock Origin Lite` plus a filtering DNS resolver such as Quad9.

### D3. Support uses `hello@comonad.co.uk` and security uses `security@comonad.co.uk`

General support, feedback, and opt-in crash reports go to `hello@comonad.co.uk`, alongside public GitHub Issues at `https://github.com/vahaah/stanene/issues`.
Vulnerability reports go privately through GitHub Security Advisories or `security@comonad.co.uk` (`.github/SECURITY.md`).

## Domain and effects

Terms. none

None. These operational policies keep telemetry off and require no changes to browser runtime domains.

## Consequences

- Monthly infrastructure cost stays `$0` with zero repository secrets and zero third-party data processors.
- Users inspect crash reports and sanitized logs before anything leaves their Mac.
- Maintainers get crash reports only when a user chooses to send mail or open a GitHub issue, rather than automatic crash aggregation.
- Users rely on extensions (`uBlock Origin Lite`) or DNS filtering (Quad9) for phishing and malware warnings unless a future ADR adds a Safe Browsing integration.

## Alternatives considered

- PostHog free tier for one-click opt-in crash summaries. Rejected to avoid operating a third-party telemetry service and processor agreement while email + local dSYM symbolization already works at `$0/month`.
- Google Safe Browsing API key or proxy backend. Rejected because embedding a key conflicts with zero-secret public builds and a hosted proxy introduces ongoing infrastructure cost and privacy exposure.
- Separate `support@comonad.co.uk` or `stanene@comonad.co.uk` mailbox. Deferred because `hello@comonad.co.uk` is already wired in `app/src/crash_report.rs` and `security@comonad.co.uk` already handles security reports.
