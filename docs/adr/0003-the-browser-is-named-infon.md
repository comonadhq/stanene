# 0003. The browser is named Infon and uses the Comonad identifiers

Status: Superseded by 0004
Date: 2026-11-29
Supersedes: none
Amends: none

## Context

The first push of the renamed mirror writes the name, the bundle id and the hosts into every commit.
ADR 0001 D3 says that the bot never rebuilds the mirror, so these values cannot change after that push.
macOS keeps 16 bytes of a process name, and the executable `<slug>-browser` must fit.
The agent socket path also has a limit of 103 bytes, and a long slug pushes it over.

Three name rounds checked approximately 110 candidates for browsers, apps, live trademarks in classes 9 and 42, domains and meanings in 14 languages.
The owner asked for a scientific name of the kind the industry uses.
Gluon failed, because a build tool for Firefox-based browsers uses the name, and the Homebrew formula `gluon` installs a binary with that name.

CoCode is signed as `uk.co.comonad.cocode` by team 2NXKTJVY86 and serves `code.comonad.co.uk`.

## Decisions

### D1. The browser is named Infon, with the slug `infon`

An infon is the unit of information in situation theory.
An attorney search in the US, EU and UK clears the name before the first push.
If that search rejects Infon, the fallback is Hopfion.

### D2. The permanent identifiers follow the CoCode pattern

The bundle id is `uk.co.comonad.infon`, and the helpers add `.helper` suffixes as CoCode does.
The site and the update feed live at `infon.comonad.co.uk`.
Mail uses the comonad.co.uk domain.
The URL scheme is `infon`.

## Domain and effects

Terms. none

None. The decision sets values in the rename rules of the tooling repo, and no domain logic changes.

> Note 2026-11-29: the owner asked for Monad, the dual of Comonad. D1 still applies.
> Monad Foundation holds live MONAD marks in classes 9 and 42, and npm `monad-browser` ships an agent browser CLI.
> Coyoneda reads as Romance slang, Yoneda has its CLI names taken, and Lambek scored 17 of 30 against 18.3 for Infon.

## Consequences

- The browser needs no domain purchase, because Comonad owns comonad.co.uk.
- `infon-browser` has 13 bytes, under the process name limit.
- Search engines can correct "infon" to "information", so the site and store pages must say "Infon browser".
- INFOR holds live software marks one letter away, so the attorney search must cover them.

## Alternatives considered

- Gluon. Rejected because a Firefox fork build tool and the Homebrew binary `gluon` use the name.
- Hopfion. Kept as the fallback, because it has the cleanest trademark result but is hard to spell after one hearing.
- Snell and Fintan. Rejected because the owner asked for a scientific name.
- A product domain such as `infonbrowser.com`. Rejected because it costs money and adds a second domain to run.
