# 0002. Every public build signs with the Comonad Apple team 2NXKTJVY86

Status: Accepted
Date: 2026-11-29
Supersedes: none
Amends: none

## Context

A signed macOS release needs an Apple Developer team.
The team id goes into the code signature, the notarization, the Keychain access of saved passwords and cookies, and the update check.
Sparkle installs an update only when the new build passes its code signature check against the installed build.
Passkeys need an entitlement that only the Account Holder of an organization account can request.
The upstream signed with its own team, and the mirror drops that team id from each commit.
Comonad already holds an organization account, team 2NXKTJVY86, and it signs the CoCode desktop app.

## Decisions

### D1. The Comonad organization team 2NXKTJVY86 signs every public build

The release workflow refuses to sign with another team.
The team id lives in the xtask release configuration that this repo owns.

## Domain and effects

Terms. none

None. The decision sets one configuration value that the release session S3 adds, and no domain logic changes.

## Consequences

- The browser needs no new Apple account, legal entity or D-U-N-S number.
- The passkey entitlement request goes through the Comonad Account Holder.
- A later move to another team breaks updates and Keychain access for each installed copy, so it needs a migration release.
- CoCode and the browser share one team, so a certificate revoke affects both apps.

## Alternatives considered

- A new organization account for the browser. Rejected because it needs a new legal entity and enrollment time, with no gain for users.
- An individual account. Rejected because an individual account cannot request the passkey entitlement.
