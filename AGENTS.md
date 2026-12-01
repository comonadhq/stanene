# AGENTS.md

Stanene Browser is a GPL-3.0-only macOS browser written in Rust with `gpui` and Chromium via CEF.

## Non-negotiables

- Speed and low overhead on macOS Apple Silicon.
- Timely Chromium security updates through `pins.json` and the CEF bump bot.
- Strict GPL-3.0-only compliance: keep `LICENSE` intact, keep `SOURCE_URL` pointing at `https://github.com/vahaah/stanene`, and keep the single credit block in `README.md`.
- Zero old brand names, domains, or keys outside the single `README.md` credit block. `scripts/name_gate.py` enforces this on every event with no path filter.
- Opt-in EU PostHog usage counts, opt-in EU Sentry crash reports, and signed Sparkle updates compile only into Apple team `2NXKTJVY86` releases; dev, unsigned, and fork builds ship with none.

## Four ways to hurt yourself

1. Never run a dev build against your real user profile (`~/Library/Application Support/Stanene Browser`). Use a temporary `HOME`.
2. Never put real passwords into dev or ad-hoc builds. Unsigned builds use the mock Keychain.
3. Never edit a signed `appcast.xml` by hand. Any byte change invalidates the EdDSA signature.
4. Never rename the Keychain service or bundle identifier (`uk.co.comonad.stanene`) after shipping signed builds.

## Verifying locally

Run the fast check suite for changed files before pushing:

```bash
just check-changed
```

For full verification on macOS:

```bash
python3 -I scripts/name_gate.py
python3 -I scripts/check_pins.py
python3 -I -m unittest discover -s scripts -p 'test_*.py'
cargo fmt --check
cargo clippy --workspace --all-targets --locked -- -D warnings
cargo test --workspace --locked
cargo run -p xtask
python3 scripts/smoke_test.py
```

## Rules for tests and PRs

- No sleeps or retries to mask flakes. Fix the root cause.
- One PR per coherent change. Use conventional commit titles (`feat(app): ...`, `fix(cef): ...`, `chore(ci): ...`).
- Never commit screenshots or PR evidence files into `.github/pr-assets/`.
- Keep `pins.json` as the sole source of truth for CEF, Chromium, and Zed pins.
- Merge `sync/upstream` PRs with merge commits only; never squash-merge `sync/upstream`.
