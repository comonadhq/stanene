# PR Review Hardening Profile

- Minimum rounds: 1
- Round cap: 2
- Required check: `Check`
- Merge policy: owner grant required; `sync/upstream` PRs must use merge commits, never squash.
- Comment rule: applies only to lines changed by the fork PR; upstream mirrored comments stay untouched.
- Gates:
  - `python3 -I scripts/name_gate.py`
  - `python3 -I scripts/check_pins.py`
  - `python3 -I -m unittest discover -s scripts -p 'test_*.py'`
  - `cargo fmt --check`
  - `cargo clippy --workspace --all-targets --locked -- -D warnings`
  - `cargo test --workspace --locked`
  - `cargo deny check advisories licenses bans sources`
  - `gitleaks git --redact --config .gitleaks.toml`
