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
| D2 | decision | A standalone repo that stays open source. It starts private, and goes public after a scan of every ref and every PR text finds 0 old words | GitHub fork button, which shows its parent and must stay public | one-way | user R1 | ADR 0001 D1 |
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
| D14 | tech | A script grown from the CEF watch runs every 6 h, owns one pin source and opens bump PRs at three levels. Its App has no Workflows write | Renovate or Dependabot for CEF | two-way | evidence | cef-updates.md 6.7 |
| D15 | rule | Patch bumps, security catch-ups and clean sync PRs merge when green and up to date. PRs that touch workflows, build scripts, patches or sources need a person | Auto-merge for all, or for none | two-way | user R1 | spec review SYNC-1 |
| D16 | rule | A CEF major bump needs a person. An AI fixer runs 3 rounds at most, on bot branches only, with a spend cap | Auto-merge for majors | two-way | user R1 | cef-updates.md 6.5 |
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
| D27 | decision | The personal GitHub account `vahaah` holds `vahaah/stanene`, public after the scan, and the private `vahaah/stanene-upstream` beside CoCode | New GitHub organization `comonadhq` | two-way | user R4 | plan |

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

State. now
Lane. tooling
Depends on. None.
Exit.
- Given the 9 upstream commits, when the bot runs, then `upstream-renamed` has 9 commits and the gate prints 0. [criterion:BIN-1] [criterion:WORDLIST-1]
- Given a clean mirror, when the bot runs again, then it writes 0 commits and opens 0 PRs. [criterion:BOOT-1]
- Given 1 new upstream commit, when the bot runs, then it opens exactly 1 PR, and a lost PR comes back on the next run. [criterion:MIRROR-1]
- Given an upstream change to a binary, the license, `.github/` or the history, then the bot writes 0 commits and opens 1 tooling issue. [criterion:SYNC-1]
- Given the renamed tip, when the gate suite runs, then 996 Rust tests and 85 Python tests pass. That is upstream less the 11 migration tests that D7 deletes. [criterion:PREPUSH-1]
Proof. `python3 -I -m unittest discover -s rebrand && python3 -I rebrand/mirror.py --dry-run --check`
Baseline. The gate prints 1888 on upstream v0.1.3, and 6 on the prototype tree, all in `DS_Store`.

| # | Step | Wave | Lane | Files | Covers | Exit | Proof | Checkpoint |
|---|---|---|---|---|---|---|---|---|
| 1 | Port the prototype rule engine with path renames, a binary scan, a hashed word list and a slug length check | W1 | a | rebrand/rename.py, rebrand/test_rename.py | D3, D6, D11 | A synthetic pair passes, a 9-letter slug fails, a second run changes no byte [criterion:NAME-LEN] | `python3 -I -m unittest rebrand.test_rename` | report |
| 2 | Write the rules, overlays and drop list for the real name | W2 | a | rebrand/rules.json, rebrand/overlays/ | D7, D8, D9, D10, D24 | 0 upstream keys, 0 unknown hosts, 0 brand names in page globals [criterion:KEYS-1] [criterion:ENDPOINT-1] [criterion:FINGERPRINT-1] | `python3 -I rebrand/rename.py --check` | report |
| 3 | Build the mirror writer with pinned rustfmt, a sorted Cargo.lock, upstream authors, trailers and renamed PR text | W2 | b | rebrand/mirror.py, rebrand/test_mirror.py | D4, D5 | 9 commits with exact identities, and a PR body from a raw old-name subject passes the gate [criterion:META-1] | `python3 -I -m unittest rebrand.test_mirror` | report |
| 4 | Run the upstream gate suite on the renamed tip with placeholder art | W3 | a | rebrand/gates.sh | D6 | Counts match upstream, and `crash-restore` is the only smoke FAIL | `bash rebrand/gates.sh` | report |
| 5 | Add the daily mirror workflow with a concurrency group, reconcile runs, conflict labels and tooling issues | W3 | b | .github/workflows/mirror.yml | D4, D15 | A fixture conflict gives an open labelled PR, auto-merge off and 1 issue [criterion:SYNC-2] | `gh workflow run mirror.yml -f fixture=conflict` | report |
| 6 | Push `upstream-renamed` and main at the same tip | W4 | integrator | .github/workflows/mirror.yml#bootstrap | D2, D5, D6, D24 | The clearance record exists, and both branches point at one SHA [criterion:TM-1] | `git ls-remote origin upstream-renamed main` | approve one-way |

### S2 The fork main is green with cocode-grade gates, the engine bots and new art

State. next
Depends on. S1
Exit.
- Given a PR with 1 old word outside the credit block, a second credit block or a changed LICENSE, then `Check` fails. [criterion:GATE-1] [criterion:GATE-2] [criterion:CREDIT-1] [criterion:GPL-1]
- Given the dev bundle, the smoke test finds the new name in 4 places and `strings` finds 0 old words. [criterion:E2E-NAME]
- Given replayed index samples, the bump bot opens 1 PR that passes the pin and patch checks. A 160 crate opens with auto-merge off. [criterion:PINS-1] [criterion:PATCH-1] [criterion:CLASSIFY-1] [criterion:DONE-1]
- Given a Zed release, the bot opens 1 PR when the 3 patches apply, and 1 issue with 0 PRs when one fails. [criterion:ZED-1]
- Given main, `Check` passes 3 runs in a row and the smoke job passes 5 reruns on one SHA. [criterion:GREEN-1]
- Given the repo, gitleaks finds 0, `cargo deny` exits 0, and no fork token has Workflows write. [criterion:SUPPRESS-1] [criterion:APP-1]
- Given the art sources, the DMG and website build pass and OCR finds 0 old words. Rulesets match D4 and D15. [criterion:ART-1] [criterion:RULESET-1] [criterion:SERIAL-1]
Proof. `gh run list --workflow ci.yml --branch main --limit 3 --json conclusion`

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
- The owner creates both repos under `vahaah`, both GitHub Apps and the secrets before S1 step 6. Steps 1 to 5 can build locally before that. These are owner gates.
- The attorney clearance of Stanene comes before S1 step 6. Steps 1 to 5 can run before it.
- S1 step 6 is a one-way door. Its checkpoint names the attorney clearance and the final D6 values.
- The public flip waits for a mirror clone scan of every ref, `refs/pull/*`, issue, PR and release text. [criterion:PUBLISH-1]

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
