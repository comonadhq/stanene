# 0001. The rename runs outside the fork, and the fork holds only renamed upstream commits

Status: Accepted
Date: 2026-11-29
Supersedes: none
Amends: none

## Context

The browser starts from an upstream GPL-3.0 macOS browser.
The owner wants no mention of the upstream name anywhere in this repo, except the credit block at the end of `README.md`.
The owner also wants upstream fixes to keep arriving after the rename.

The upstream tree holds 1888 matches of the two upstream product names in 196 files, plus 5 paths and 3 binaries.
A raw merge of upstream into a renamed tree gave 9 conflict hunks in 6 files, and 5 clean files got the old name back.
A merge from a branch of renamed upstream commits gave 1 conflict hunk, the true overlap, and 0 leaks.

A rename tool and its rules hold the upstream name by nature.
cocode keeps its codemod and a raw upstream mirror in its own repo, with exempt paths.
With that pattern, the exempt files and the raw mirror branch hold the upstream name, so this repo cannot use it.
GitHub runs scheduled workflows only from the default branch.
In a public repo, it turns them off after 60 days with no activity.

## Decisions

### D1. The browser lives in a standalone repo that stays open source

The repo is not a GitHub fork, because a fork shows its parent and stays in the parent's network.
It starts private, and it goes public after a scan of every ref, `refs/pull/*`, issue, PR and release text finds 0 old words.

### D2. A private tooling repo holds the rename tool, its rules and the raw upstream

The tooling repo runs the schedule.
Its GitHub App has Workflows write and pushes to this repo.
This repo never holds the tool, the rules, the raw upstream or the upstream URL outside the credit block.

### D3. The bot replays each upstream commit, renamed, onto `upstream-renamed`

The bot renames the tree, runs a pinned rustfmt, sorts `Cargo.lock` and checks for 0 old words before each commit.
It opens `sync/upstream` to `main`, and sync PRs merge with a merge commit, never a squash.
It stops and opens a tooling issue when upstream changes a binary, the license, `.github/` or its history.

### D4. History starts from the renamed upstream commits, as upstream wrote them

Each commit keeps its upstream author, its dates and its comments, renamed.
Each commit has one `Upstream-Commit:` trailer, or one `Rule-Change:` trailer for a change of the rules.
The house comment rule covers only the lines that this repo changes.

### D5. The name gate in this repo compares hashed word windows

The gate holds SHA-256 hashes of the old words, not the words.
So it needs no secret, and it runs on Dependabot PRs and outside PRs too.
It fails when its hash list is empty, and it allows the old words only inside the one credit block in `README.md`.

## Domain and effects

Terms. none

```domain
context Rebrand
agg  MirrorBranch @ tooling/rebrand/mirror.py: Synced, Sync -> MirrorCommitted
inv  I1 MirrorBranch: no gate word in any tree, path, message, identity or bot text outside the credit block
inv  I2 MirrorBranch: each commit has one Upstream-Commit or one Rule-Change trailer
cap  Git [spawn, fs-write] @ tooling/rebrand/git.py: commit(write), push(write)
step rename : UpstreamTree -> RenamedTree
step check : RenamedTree -> Eff<never, NameLeak, RenamedTree>
flow sync = rename >=> check
law  L1 I1 rename is idempotent and a second run changes no byte   check: prop rename-idempotent
law  L2 I1 the gate prints 0 on the renamed tree and 1888 on upstream v0.1.3   check: prop name-gate-control
rung R2
```

## Consequences

- Upstream fixes arrive as PRs that conflict only where this repo changed the same lines.
- A change of the name after the first push stays in every earlier commit, because the bot never rebuilds the mirror. The name needs an attorney clearance before that push.
- Two repos and two GitHub Apps exist. Only the tooling repo holds a key that can edit workflows.
- A rule that stops applying after an upstream change stops the bot. It never pushes a partial rename.

## Alternatives considered

- The cocode pattern, with the codemod and a raw mirror in this repo. Rejected because 5 files and 1 branch then hold the old name.
- A raw merge of upstream with a rename after each merge. Rejected because it gave 9 conflict hunks and 5 leaks in one test.
- Renamed patches applied with `git am`. Rejected because a patch fails when a local edit is within 3 lines of an upstream hunk.
- One fresh import commit. Rejected because it loses the upstream authors and makes the first sync a merge of unrelated histories.
- A secret that holds the old words for the gate. Rejected because Dependabot and outside PRs get no repo secrets.
