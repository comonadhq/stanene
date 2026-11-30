# 0004. The browser is named Stanene and uses the Comonad identifiers

Status: Accepted
Date: 2026-11-30
Supersedes: 0003
Amends: none

## Context

The first push of the renamed mirror writes the name, the bundle id and the hosts into every commit.
ADR 0001 D3 says that the bot never rebuilds the mirror, so these values cannot change after that push.
macOS keeps 16 bytes of a process name, and the executable `<slug>-browser` must fit.
The agent socket path also has a limit of 103 bytes, and a long slug pushes it over.

ADR 0003 chose Infon, which sits one letter from live `INFOR` software marks in classes 9 and 42.
Search engines also correct `"infon"` to `"information"`.
Round 4 screened 341 fresh candidates across science, materials and the Comonad family.
Checks covered USPTO exact and 1-edit fuzzy queries, package registries, GitHub, the Mac App Store, domains, web products and Wiktionary.
Stanene returned 0 exact and 0 fuzzy USPTO records across all classes.
It also returned 0 package collisions, 0 Mac App Store apps and 0 browser or AI software conflicts.

CoCode is signed as `uk.co.comonad.cocode` by team `2NXKTJVY86` and serves `code.comonad.co.uk`.

## Decisions

### D1. The browser is named Stanene, with the slug `stanene`

Stanene is a 2D sheet of tin, one atom thick, and a topological insulator with zero-resistance edges.
An attorney search in the US, EU, UK and WIPO clears the name before the first push.
An App Store Connect check and a 5-person hear-once test also run before that push.
If clearance rejects Stanene, the fallback is CoBind.

### D2. The permanent identifiers follow the CoCode pattern

The app is `Stanene.app`, the executable is `stanene-browser`, and the CLI and MCP server name is `stanene`.
The bundle id is `uk.co.comonad.stanene`, and the helpers add `.helper` and `.helper.gpu` suffixes as CoCode does.
The site and the update feed live at `stanene.comonad.co.uk`.
Mail uses the `comonad.co.uk` domain.
The URL scheme is `stanene`, and the environment prefix is `STANENE_DEV_`.

> Amended 2026-11-30: D2 said "The app is `Stanene.app`". The release bundle is `Stanene Browser.app` and the dev bundle is `stanene-browser.app`, matching `app/src/brand.rs`.

## Domain and effects

Terms. none

None. The decision sets values in the rename rules of the tooling repo, and no domain logic changes.

## Consequences

- The browser needs no domain purchase, because Comonad owns `comonad.co.uk`.
- `stanene-browser` is 15 bytes, under the 16-byte macOS process-name limit.
- `stanene` is free on crates.io, npm, PyPI, Homebrew and the Mac App Store.
- EUIPO, UK IPO, WIPO and App Store Connect need clearance before S1 step 6, because bot walls or login gates blocked automated checks.
- Hearers can mishear the ending of `"Stanene"`, and `"stan"` has modern fan slang, so a 5-person hear-once test runs before the first push.

## Alternatives considered

- Infon. Superseded because live `INFOR` marks sit one letter away in classes 9 and 42, and search engines replace `"infon"` with `"information"`.
- CoBind. Kept as the fallback because it fits the Comonad and CoCode family. It has 0 live class 9, 42 or 38 exact USPTO marks and 0 dev-tool fuzzy hits.
- Nitride. Rejected because it sits one letter from nitrile gloves and small crates.io and npm libraries use the name.
- CoSlice and CoEnd. Rejected because they read as weaker standalone brands for a browser than Stanene.
- Hopfion, Gluon and Monad. Rejected in earlier rounds. `Hopfion` is hard to spell, `Gluon` collides with a Firefox tool and Homebrew, and `Monad` holds live software marks and a CLI.
- A product domain such as `stanenebrowser.com` as the primary host. Rejected because Comonad already runs `comonad.co.uk`.
