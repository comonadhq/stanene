---
plan: fork-bootstrap
tier: standard
status: active
home: repo
tracker: none
delegate: on
checkpoints: report
owner-gates: [production merge, hosted migration, money, legal, accounts, secrets, client messages, destructive resets]
execute: none
reviewed: 2026-11-30
---

# The owner ships a renamed browser fork that takes engine and upstream updates by bot PRs

The upstream is a GPL-3.0 macOS browser, a Rust and gpui shell over Chromium through CEF 158.
The owner wants a full rename, automated Chromium updates and CI on the cocode pattern.
Today the upstream CI on main never passed, releases are manual on one Mac, and the engine is one Chromium major behind.
This plan delivers the fork and its automation. A later programme plan holds new browser features.

## Context

- Upstream has 9 commits, v0.1.3, 80k lines of Rust, GPL-3.0-only. Its URL lives only in the tooling repo and in the README credit block.
- The gate words match 1888 times in 196 files. The current name has 1603 matches and the older name has 285.
- Five paths and three binaries hold the old name. `DS_Store` holds it in bytes, and two rasters show it in pixels.
- 68 older-name matches are profile migration code. 28 matches are not the brand, and they still must change.
- A text replace misses the upstream PostHog key, Sparkle key, Apple team id, core extension key, CEF C symbols and brand art.
- Upstream CI ran 11 times on main with 0 green runs. The cause is the `crash-restore` smoke check.
- A Chrome release reaches a `cef` crate in a median of 5.3 days (n=60). CEF builds only even milestones now.
- A codec CEF build needs about 200 GB of disk and 3 h 15 min. A hosted macOS runner has 14 GB.
- cocode is a renamed fork too. It keeps its codemod and a raw mirror in its own repo. This fork is stricter.
- The prototype renamed upstream with a placeholder name. Text and path matches went to 0, and 6 binary matches stay in `DS_Store`.
- On that tree rustfmt, clippy, rustdoc, the bundle and 85 Python tests passed. Two xtask tests fail on files that the fork makes again.
- The sync demo renamed one upstream diff and got the same tree as the mirror commit. The merge into a fork branch had 0 conflicts.
- The house comment hook refused the prototype commit, because 32 renamed upstream comments are longer than 2 lines.
- Research reports name the upstream, so they stay outside this repo, in the research folder of the planning session.

## Goal

Goal. A standalone repo under the new name builds green and holds no old name outside one README credit block.
Decision. Is the renamed fork safe to publish and to build features on?
Done when. The name gate prints 0 on main, and replayed bump and sync fixtures each open 1 PR that passes `Check`. Today the gate prints 1888 on upstream.

## Scope

- In. The name and the permanent identifiers. The rename tool, the mirror bot and the sync PRs.
- In. CI on the cocode pattern, supply-chain gates, the CEF and Zed bump bots, brand art, agent files.
- Out. New browser features, such as total recall and a research canvas. A later programme plan holds them.
- Out. The signed release, the update feed and the security review. S3 holds them.
- Out. The codec CEF build in S4, and operations such as crash reports and Safe Browsing in S6.
- Out. An import of profiles from the upstream app. The fork starts clean.

## Decisions

| # | Kind | Decision | Rejected | Door | Settled | Record |
|---|---|---|---|---|---|---|
| D1 | goal | This plan ships the fork and its automation. Features go to a later programme plan | Features in this plan | two-way | user R1 | plan |
| D2 | decision | A standalone public repo (`https://github.com/vahaah/stanene`) with zero secrets. Published after a full-ref mirror and GitHub API scan found 0 old words and 0 secrets | GitHub fork button, or storing repo secrets in the public fork | one-way | user R5 | ADR 0001 D1 |
| D3 | tech | A private tooling repo holds the rename tool, the rules and the raw upstream. The fork holds only renamed content | cocode pattern with exempt paths in the fork | one-way | user R1 | ADR 0001 D2 |
| D4 | tech | The bot replays each upstream commit, renamed, onto `upstream-renamed`, and opens `sync/upstream` to main. Sync PRs merge with merge commits | Raw merge, 9 conflict hunks and 5 leaks | two-way | evidence | ADR 0001 D3 |
| D5 | decision | History starts from the renamed upstream commits with upstream authors and comments. Each has an `Upstream-Commit:` or `Rule-Change:` trailer. The comment rule covers only lines the fork changes | One fresh import commit | one-way | user R1 | ADR 0001 D4 |
| D6 | rule | Bundle id `uk.co.comonad.<slug>`, site and feed at `<slug>.comonad.co.uk`, mail at comonad.co.uk. All are final before the first push. The slug has 8 letters or fewer | Buy a product domain now | one-way | user R2 | ADR 0004 D2 |
| D7 | rule | Delete the older-name profile migration code. Do not rename it | Rename it, or import upstream profiles | two-way | user R1 | rename-inventory.md 8 |
| D8 | rule | Names that web pages can see hold neither the old nor the new name. The core extension gets a new key | Brand names that a page can fingerprint | two-way | user R1 | rename-inventory.md 5.4 |
| D9 | rule | Each mirror commit drops the upstream PostHog key, team id, Sparkle key and hosts. Telemetry and updates stay off until the fork owns them | Keep the keys | two-way | evidence | rename-inventory.md 7 |
| D10 | rule | The fork owns `.github/`, `website/`, brand rasters, `DS_Store`, `xtask/updates.json`, `xtask/telemetry.json`, the signed feed fixture and `docs/benchmarks/`. The mirror drops them | Sync them from upstream | two-way | user R1 | critic 20 |
| D11 | rule | The name gate compares hashed word windows, so it needs no secret. It runs on every event with no path filter, and it fails on an empty list | A secret, which Dependabot and fork PRs do not get | two-way | user R1 | ADR 0001 D5 |
| D12 | tech | CI follows cocode with one required `Check`, SHA pins, least privilege, timeouts, PR-only cancel and caches saved on failure. CI uploads logs, never app bundles | Upstream CI | two-way | user R1 | cocode-ci.md 4 |
| D13 | tech | Gates add `cargo deny` over vendored Zed, gitleaks, actionlint, zizmor, ruff, shellcheck, a website build and a CEF hash check. Fix each reachable advisory. The owner approves an ignore list with its count | No supply-chain gates | two-way | user R1 | upstream-audit.md 9 |
| D14 | tech | A script grown from the CEF watch runs every 6 h, owns one pin source and opens bump PRs at three levels using scoped `github.token` with zero repo secrets and no Workflows write | Renovate or Dependabot for CEF, or storing bot secrets in the public repo | two-way | user R5 | cef-updates.md 6.7 |
| D15 | rule | Patch bumps, security catch-ups and clean sync PRs merge when green and up to date. PRs that touch workflows, build scripts, patches or sources need a person | Auto-merge for all, or for none | two-way | user R1 | spec review SYNC-1 |
| D16 | rule | A CEF major bump needs a person. AI major-bump repairs run locally or from private tooling, never with API keys stored in the public repo | Auto-merge for majors, or storing `ANTHROPIC_API_KEY` in public repo secrets | two-way | user R5 | cef-updates.md 6.5 |
| D17 | tech | A weekly bot bumps the Zed revision with `git apply --3way`, and opens an issue when a patch fails. The gpui patches go to Zed after a CLA check | Manual Zed bumps | two-way | user R1 | upstream-audit.md 7 |
| D18 | tech | Dependabot updates other crates and actions, and ignores `cef`, `cef-dll-sys` and `download-cef` | One tool for all | two-way | user R1 | cef-updates.md 6.1 |
| D19 | tech | The repo has AGENTS.md, a CLAUDE.md that points at it, `.astack/profile.json`, a hardening profile and SECURITY.md | No agent files | two-way | user R1 | cocode-ci.md 5.9 |
| D20 | tech | Main goes green with credited ports of the `crash-restore` fix and the typed CGColor return. No new expected failure | Add the check to EXPECTED_FAILURES | two-way | user R1 | upstream-audit.md 5 |
| D21 | tech | The dead Windows backend `platform/wry` goes before the CI rewrite | Keep it | two-way | user R1 | upstream-audit.md F13 |
| D22 | goal | No user gets a Chrome fix before S3 ships a signed build. After S3, a security catch-up ships within 72 h of its crate | Publish dev builds | two-way | user R1 | critic 11 |
| D23 | decision | A new mark replaces the planet, which is an image of the old name. Placeholder art holds until the owner approves the mark | Keep the planet | two-way | user R1 | rename-inventory.md 10 |
| D24 | decision | The new name is Stanene, slug `stanene`, a 2D tin topological insulator with zero-resistance edges. An attorney clears it before the first push. CoBind is the fallback | Infon, one letter from live INFOR marks and corrected to "information". Gluon, taken by a Firefox fork build tool and Homebrew | one-way | user R4 | ADR 0004 D1 |
| D25 | decision | The Apple Developer organization account is Comonad, Team ID 2NXKTJVY86. It signs every public build | A new account for the browser | one-way | user R1 | ADR 0002 D1 |
| D26 | goal | The owner gets a builder Mac with 32 GB RAM and a 500 GB SSD, and asks counsel about codec patents and the GPL credit text, before S3 and S4 | Stock CEF with no H.264 | two-way | user R2 | plan |
| D27 | decision | The personal GitHub account `vahaah` holds public `vahaah/stanene` with zero secrets (unlimited free Actions and free branch rulesets) and private `vahaah/stanene-upstream` beside CoCode | New GitHub organization `comonadhq`, or secrets on `vahaah/stanene` | two-way | user R5 | plan |

## Domain and effects

```domain
context Rebrand
agg  MirrorBranch @ tooling/rebrand/mirror.py: Synced, Sync -> MirrorCommitted
inv  I1 MirrorBranch: no gate word in any tree, path, message, identity or bot text outside the credit block
inv  I2 MirrorBranch: each commit has one Upstream-Commit or one Rule-Change trailer
cap  Git [spawn, fs-write] @ tooling/rebrand/git.py: commit(write), push(write)
cap  UpstreamFetch [network] @ tooling/rebrand/mirror.py: fetch(read)
step rename : UpstreamTree -> RenamedTree
step check : RenamedTree -> Eff<never, NameLeak, RenamedTree>
flow sync = rename >=> check
law  L1 I1 rename is idempotent and a second run changes no byte   check: prop rename-idempotent
law  L2 I1 the gate prints 0 on the renamed tree and 1888 on upstream v0.1.3   check: prop name-gate-control
rung R2
```

## Sessions

### S1 The mirror bot writes a renamed upstream branch that passes the upstream gates

State. done
Lane. tooling

### S2 The fork main is green with cocode-grade gates, the engine bots and new art

State. now
Lane. fork
Depends on. S1
Exit.
- Given a PR with 1 old word outside the credit block, a second credit block or a changed LICENSE, then `Check` fails. [criterion:GATE-1] [criterion:GATE-2] [criterion:CREDIT-1] [criterion:GPL-1]
- Given the dev bundle, the smoke test finds the new name in 4 places and `strings` finds 0 old words. [criterion:E2E-NAME]
- Given replayed index samples, the bump bot opens 1 PR that passes the pin and patch checks. A 160 crate opens with auto-merge off. [criterion:PINS-1] [criterion:PATCH-1] [criterion:CLASSIFY-1] [criterion:DONE-1]
- Given a Zed release, the bot opens 1 PR when the 3 patches apply, and 1 issue with 0 PRs when one fails. [criterion:ZED-1]
- Given main, `Check` passes 3 runs in a row and the smoke job passes 5 reruns on one SHA. [criterion:GREEN-1]
- Given the repo, gitleaks finds 0, `cargo deny` exits 0, and no fork workflow uses repo secrets or Workflows write. [criterion:SUPPRESS-1] [criterion:APP-1]
- Given the art sources, the DMG and website build pass and OCR finds 0 old words. Rulesets match D4 and D15. [criterion:ART-1] [criterion:RULESET-1] [criterion:SERIAL-1]
Proof. `gh run list --workflow ci.yml --branch main --limit 3 --json conclusion`
Baseline. Upstream CI ran 11 times on main with 0 green runs.

| # | Step | Wave | Lane | Files | Covers | Exit | Proof | Checkpoint |
|---|---|---|---|---|---|---|---|---|
| 1 | Remove dead Windows wry backend and port credited CGColor and crash-restore fixes | W1 | a | crates/gpui-cef/, app/src/window_chrome.rs, app/src/browser/pages.rs | D20, D21 | `crash-restore` and workspace tests pass | `cargo test --workspace --locked` | report |
| 2 | Add fork-owned brand icons, DMG layout and raster, Astro website, OG image, notices, and welcome lattice | W1 | b | app/assets/, app/src/extensions/, xtask/dmg/, website/ | D9, D10, D23 | Website builds and OCR reports 0 old words [criterion:ART-1] | `npm --prefix website run build` | report |
| 3 | Unify engine pins in `pins.json` and add pin, patch, CEF bump, and Zed bump scripts | W2 | a | pins.json, scripts/check_pins.py, scripts/check_cef_patches.py, scripts/cef_bump.py, scripts/zed_bump.py | D14, D16, D17 | Replay fixtures and patch checks pass [criterion:PINS-1] [criterion:PATCH-1] [criterion:ZED-1] | `python3 -I -m unittest discover -s scripts -p 'test_*.py'` | report |
| 4 | Add `cargo-deny`, `gitleaks`, zero-secrets cocode CI, hashed `name_gate.py`, and agent docs | W2 | b | deny.toml, .gitleaks.toml, .github/workflows/, scripts/name_gate.py, AGENTS.md | D11, D12, D13, D18, D19 | `cargo-deny`, `gitleaks`, `actionlint`, `zizmor`, and `name_gate` report 0 findings [criterion:SUPPRESS-1] [criterion:APP-1] | `python3 -I scripts/name_gate.py` | report |
| 5 | Publish `vahaah/stanene` after full-ref scan, enforce branch rulesets, merge PR #1, and prove green `main` | W3 | integrator | .github/workflows/ci.yml, docs/plans/fork-bootstrap.md | D2, D4, D15, D27 | Public repo has 0 leaks and 0 secrets, rulesets active, and `Check` passes 3 main runs [criterion:PUBLISH-1] [criterion:RULESET-1] [criterion:GREEN-1] | `gh run list --workflow ci.yml --branch main --limit 3` | report |

### S3 A tagged version ships as a signed, notarized build with a signed feed

State. later
Depends on. S2
Fog. It needs these items.
- An Apple organization account, a domain, a feed host, and the fork's Sparkle key with its custody.
- A security review of the DevTools pipe and the extension bridge.
- A GPL source link for each release, and a walk of the app as a new user.

### S4 Each CEF version gets a codec build on a self-hosted builder

State. later
Depends on. S2
Fog. It needs a builder Mac with 32 GB RAM, a 500 GB SSD, macOS 26.6 and Xcode 27. It also needs archive storage and a legal view on codec patents.

### S5 Launch and memory budgets gate each engine bump

State. later
Depends on. S2
Fog. Nobody measured the noise of `scripts/bench.py` on hosted macOS runners.

### S6 The fork has crash reports, a Safe Browsing decision, a support mailbox and a known-limits page

State. later
Depends on. S3
Fog. The upstream app has no Safe Browsing key. The fork has no crash service after D9.

## How each step runs

- S1 runs in the private tooling repo. Its paths are relative to that repo. The fork gets only the pushed branches and the sync PRs.
- `vahaah/stanene` is public with zero repository secrets, and `name_gate.py` blocks any `secrets.*` reference in public workflows.
- `vahaah/stanene-upstream` stays private for raw upstream mirroring and holds `UPSTREAM_REPO_URL`.
- The public flip passed `[criterion:PUBLISH-1]` with 0 mirror leaks, 0 GitHub metadata leaks, 0 `gitleaks` hits, and 0 repository secrets.
- Branch rulesets `protect-main` and `protect-upstream-renamed` are active on public `vahaah/stanene`.

## Proof

- The gate prints 0 on main and 1888 on upstream v0.1.3.
- `Check` is green on 3 main runs, on 1 replayed CEF patch bump PR and on 1 fixture sync PR.

## Premises

- A text rename plus overlays keeps the build green. A gate suite failure on the real-name tip in S1 step 4 falsifies it.
- Upstream keeps one first-parent main under GPL-3.0-only. A force-push or a LICENSE change falsifies it, and the bot then stops.
- The `cef` crate keeps the version form `<crate>+<cef>`. A crate release without the CEF version falsifies it.
- `cargo deny` and gitleaks can reach 0 with no baseline. Today they report 14 crates with advisories and 3 keys in the first commit.

## Risks

- A rejected name after the first push stays in every mirror commit, because the bot never rebuilds the mirror. So clearance comes first.
- Bot walls and login gates blocked automated checks of EUIPO, UK IPO, WIPO and App Store Connect. Hearers can also mishear the ending of "Stanene". The attorney search, an App Store Connect check and a 5-person hear-once test gate S1 step 6.
- A semantic overlay can stop applying after an upstream change. The bot then stops and opens a tooling issue. It never pushes a partial rename.
- GitHub turns off schedules in a public repo after 60 days with no activity. The schedules run from the private tooling repo.

## Unresolved questions

None.
