#!/usr/bin/env python3
"""Automated CEF and Chromium bump classifier, pin updater, and PR/issue manager."""

from __future__ import annotations

import argparse
import dataclasses
import datetime
import json
import pathlib
import re
import subprocess
import sys
import urllib.request
from typing import Any

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import cef_watch

ROOT = pathlib.Path(__file__).resolve().parent.parent
CHROME_STABLE_URL = (
    "https://chromiumdash.appspot.com/fetch_releases?channel=Stable&platform=Mac&num=50"
)
CHROME_EXTENDED_URL = (
    "https://chromiumdash.appspot.com/fetch_releases?channel=Extended&platform=Mac&num=50"
)
USER_AGENT = "stanene-cef-bump (scheduled GitHub Actions job)"
CHROME_GAP_ESCALATE_DAYS = 7
CEF_WAIT_ESCALATE_DAYS = 4


@dataclasses.dataclass(frozen=True)
class CefBuild:
    cef_version: str
    cef_short_commit: str
    chromium_version: str
    channel: str
    last_modified: datetime.datetime | None


@dataclasses.dataclass(frozen=True)
class ChromeRelease:
    version: str
    channel: str
    time_utc: datetime.datetime | None


@dataclasses.dataclass(frozen=True)
class Action:
    kind: str
    level: str | None
    auto_merge: bool
    title: str
    labels: tuple[str, ...]
    details: dict[str, Any]


def _parse_iso(value: str | None) -> datetime.datetime | None:
    if not value or not isinstance(value, str):
        return None
    try:
        dt = datetime.datetime.fromisoformat(value)
        return dt if dt.tzinfo else dt.replace(tzinfo=datetime.UTC)
    except ValueError:
        return None


def _parse_epoch_ms(value: Any) -> datetime.datetime | None:
    if isinstance(value, (int, float)) and value > 0:
        return datetime.datetime.fromtimestamp(value / 1000.0, tz=datetime.UTC)
    if isinstance(value, str):
        return _parse_iso(value)
    return None


def parse_cef_builds(index: dict[str, Any], platform: str = cef_watch.PLATFORM) -> list[CefBuild]:
    builds: dict[tuple[str, str], CefBuild] = {}
    for entry in index.get(platform, {}).get("versions", []):
        raw_cef = entry.get("cef_version")
        chromium = entry.get("chromium_version")
        channel = entry.get("channel")
        if channel not in ("stable", "beta") or not (cef_watch.safe(raw_cef) and cef_watch.safe(chromium)):
            continue
        parts = raw_cef.split("+")
        cef_ver = parts[0]
        short_sha = ""
        for part in parts[1:]:
            if part.startswith("g") and re.match(r"^g[0-9a-f]{7,40}$", part):
                short_sha = part[1:]
                break
        files = entry.get("files") or []
        lm = _parse_iso(files[0].get("last_modified")) if files and isinstance(files[0], dict) else None
        key = (channel, cef_ver)
        if key not in builds:
            builds[key] = CefBuild(cef_ver, short_sha, chromium, channel, lm)
    return sorted(builds.values(), key=lambda b: cef_watch.numbers(b.cef_version), reverse=True)


def parse_chrome_releases(
    stable: list[dict[str, Any]] | None,
    extended: list[dict[str, Any]] | None,
) -> list[ChromeRelease]:
    found: dict[str, ChromeRelease] = {}
    for channel_name, items in (("Stable", stable or []), ("Extended", extended or [])):
        if not isinstance(items, list):
            continue
        for item in items:
            if not isinstance(item, dict):
                continue
            ver = item.get("version")
            if not cef_watch.safe(ver):
                continue
            major = cef_watch.numbers(ver)[0]
            if major % 2 != 0:
                continue
            ts = _parse_epoch_ms(item.get("time"))
            prev = found.get(ver)
            if prev is None or (ts and (prev.time_utc is None or ts < prev.time_utc)):
                found[ver] = ChromeRelease(ver, channel_name, ts)
    return sorted(found.values(), key=lambda r: cef_watch.numbers(r.version), reverse=True)


def parse_crate_versions(crate: dict[str, Any]) -> list[str]:
    found: list[str] = []
    for entry in crate.get("versions", []):
        num = entry.get("num")
        if entry.get("yanked") or not cef_watch.safe(num) or "-" in num.split("+")[0]:
            continue
        if cef_watch.crate_cef_version(num):
            found.append(num)

    def sort_key(ver: str) -> tuple[tuple[int, ...], tuple[int, ...]]:
        crate_part, _, cef_part = ver.partition("+")
        return (cef_watch.numbers(cef_part), cef_watch.numbers(crate_part))

    return sorted(found, key=sort_key, reverse=True)


def _crate_key(ver: str) -> tuple[tuple[int, ...], tuple[int, ...]]:
    crate_part, _, cef_part = ver.partition("+")
    return (cef_watch.numbers(cef_part), cef_watch.numbers(crate_part))


def classify(
    pins: dict[str, str],
    *,
    index: dict[str, Any] | None,
    crate: dict[str, Any] | None,
    chrome_stable: list[dict[str, Any]] | None,
    chrome_extended: list[dict[str, Any]] | None,
    now: datetime.datetime,
) -> list[Action]:
    """Classify available engine updates into deterministic bot actions."""
    actions: list[Action] = []
    pinned_crate = pins["cef_crate"]
    pinned_cef = pins["cef_version"]
    pinned_chromium = pins["chromium_version"]
    pinned_major = cef_watch.numbers(pinned_cef)[0]

    builds = parse_cef_builds(index) if index is not None else []
    stable_builds = [b for b in builds if b.channel == "stable"]
    beta_builds = [b for b in builds if b.channel == "beta"]
    builds_by_cef = {b.cef_version: b for b in stable_builds}

    if crate is not None:
        versions = parse_crate_versions(crate)
        same_major_newer = [
            v
            for v in versions
            if cef_watch.numbers(cef_watch.crate_cef_version(v))[0] == pinned_major
            and _crate_key(v) > _crate_key(pinned_crate)
        ]
        if same_major_newer:
            target = same_major_newer[0]
            target_cef = cef_watch.crate_cef_version(target)
            build = builds_by_cef.get(target_cef)
            actions.append(
                Action(
                    kind="crate-patch",
                    level="a",
                    auto_merge=True,
                    title=f"chore(cef): bump cef crate to {target}",
                    labels=("cef-update", "engine-change"),
                    details={
                        "cef_crate": target,
                        "cef_version": target_cef,
                        "cef_short_commit": build.cef_short_commit if build else "",
                        "chromium_version": build.chromium_version if build else pinned_chromium,
                    },
                )
            )

        major_newer = [
            v
            for v in versions
            if cef_watch.numbers(cef_watch.crate_cef_version(v))[0] > pinned_major
            and cef_watch.numbers(cef_watch.crate_cef_version(v))[0] % 2 == 0
        ]
        if major_newer:
            target = major_newer[0]
            target_cef = cef_watch.crate_cef_version(target)
            target_major = cef_watch.numbers(target_cef)[0]
            build = builds_by_cef.get(target_cef)
            actions.append(
                Action(
                    kind="major",
                    level="b",
                    auto_merge=False,
                    title=f"feat(cef): upgrade to CEF {target_major} ({target})",
                    labels=("cef-update", "engine-change", "needs-human-review"),
                    details={
                        "cef_crate": target,
                        "cef_version": target_cef,
                        "cef_major": target_major,
                        "cef_short_commit": build.cef_short_commit if build else "",
                        "chromium_version": build.chromium_version if build else "",
                    },
                )
            )

    if index is not None:
        same_cef_newer = [
            b
            for b in stable_builds
            if cef_watch.numbers(b.cef_version)[0] == pinned_major
            and cef_watch.numbers(b.cef_version) > cef_watch.numbers(pinned_cef)
        ]
        has_crate_patch = any(a.kind == "crate-patch" for a in actions)
        if same_cef_newer and not has_crate_patch:
            top = same_cef_newer[0]
            age_days = (now - top.last_modified).days if top.last_modified else 0
            actions.append(
                Action(
                    kind="cef-without-crate",
                    level=None,
                    auto_merge=False,
                    title=f"CEF {top.cef_version} waiting on cef crate",
                    labels=("cef-update",),
                    details={
                        "cef_version": top.cef_version,
                        "chromium_version": top.chromium_version,
                        "age_days": age_days,
                        "escalate": age_days >= CEF_WAIT_ESCALATE_DAYS,
                    },
                )
            )

        next_even = pinned_major + 2
        next_betas = [b for b in beta_builds if cef_watch.numbers(b.cef_version)[0] == next_even]
        if next_betas:
            top_beta = next_betas[0]
            actions.append(
                Action(
                    kind="major-beta",
                    level="b",
                    auto_merge=False,
                    title=f"Early warning: CEF {next_even} beta ({top_beta.cef_version})",
                    labels=("cef-update",),
                    details={
                        "cef_version": top_beta.cef_version,
                        "chromium_version": top_beta.chromium_version,
                    },
                )
            )

    if chrome_stable is not None or chrome_extended is not None:
        releases = parse_chrome_releases(chrome_stable, chrome_extended)
        pinned_milestone_releases = [
            r
            for r in releases
            if cef_watch.numbers(r.version)[0] == pinned_major
            and cef_watch.numbers(r.version) > cef_watch.numbers(pinned_chromium)
        ]
        if pinned_milestone_releases:
            newest_chrome = pinned_milestone_releases[0]
            oldest_gap = min(
                pinned_milestone_releases,
                key=lambda r: r.time_utc or now,
            )
            age_days = (now - oldest_gap.time_utc).days if oldest_gap.time_utc else 0
            escalate = age_days >= CHROME_GAP_ESCALATE_DAYS
            labels = ("security", "cef-update") if escalate else ("cef-update",)
            actions.append(
                Action(
                    kind="chrome-gap",
                    level="c",
                    auto_merge=False,
                    title=f"Chrome {newest_chrome.version} security gap on milestone {pinned_major}",
                    labels=labels,
                    details={
                        "chrome_version": newest_chrome.version,
                        "channel": newest_chrome.channel,
                        "age_days": age_days,
                        "escalate": escalate,
                    },
                )
            )

    return actions


def apply_pin_update(
    root: pathlib.Path,
    *,
    cef_crate: str,
    cef_version: str,
    cef_commit: str,
    chromium_version: str,
    update_cargo_toml: bool = False,
) -> dict[str, str]:
    pins_path = root / "pins.json"
    pins = json.loads(pins_path.read_text(encoding="utf-8"))
    branch = chromium_version.split(".")[2] if len(chromium_version.split(".")) == 4 else pins["cef_branch"]
    pins.update(
        {
            "cef_crate": cef_crate,
            "cef_version": cef_version,
            "cef_branch": branch,
            "cef_commit": cef_commit,
            "chromium_version": chromium_version,
        }
    )
    pins_path.write_text(json.dumps(pins, indent=2) + "\n", encoding="utf-8")

    if update_cargo_toml:
        toml_path = root / "Cargo.toml"
        crate_major = cef_crate.split(".")[0]
        text = toml_path.read_text(encoding="utf-8")
        updated = re.sub(r'^cef\s*=\s*"[^"]+"', f'cef = "{crate_major}"', text, count=1, flags=re.MULTILINE)
        toml_path.write_text(updated, encoding="utf-8")
    return pins


def check_main_revert(forge: Any, main_runs: list[dict[str, Any]], bot_prefixes: tuple[str, ...] = ("bot/", "sync/")) -> int | None:
    """Open 1 revert PR if the latest main Check failed on a bot-merged commit."""
    if not main_runs:
        return None
    latest = main_runs[0]
    if latest.get("conclusion") != "failure":
        return None
    head_sha = latest.get("headSha", "")
    pr_branch = latest.get("headBranch", "")
    commit_msg = latest.get("commitMessage", "")
    is_bot_commit = pr_branch.startswith(bot_prefixes) or commit_msg.startswith(
        ("chore(cef):", "chore(zed):", "Sync upstream")
    )
    if not head_sha or not is_bot_commit:
        return None
    return forge.open_revert_pr(head_sha, latest.get("url", ""))


def resolve_full_cef_commit(short_sha: str, fallback: str, commit_map: dict[str, str] | None = None) -> str:
    if commit_map and short_sha in commit_map:
        return commit_map[short_sha]
    if re.match(r"^[0-9a-f]{40}$", short_sha):
        return short_sha
    if not short_sha:
        return fallback
    url = f"https://api.github.com/repos/chromiumembedded/cef/commits/{short_sha}"
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/vnd.github+json"})
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            sha = data.get("sha", "")
            if re.match(r"^[0-9a-f]{40}$", sha):
                return sha
    except (OSError, ValueError) as exc:
        print(f"warning: could not resolve CEF commit {short_sha}: {exc}", file=sys.stderr)
    return fallback


class DryRunForge:
    def __init__(self) -> None:
        self.prs: list[dict[str, Any]] = []
        self.issues: list[dict[str, Any]] = []
        self.reverts: list[dict[str, Any]] = []

    def open_or_update_pr(self, *, branch: str, title: str, body: str, labels: tuple[str, ...], auto_merge: bool) -> int:
        num = len(self.prs) + 1
        self.prs.append(
            {"number": num, "branch": branch, "title": title, "body": body, "labels": list(labels), "auto_merge": auto_merge}
        )
        return num

    def open_or_update_issue(self, *, title: str, body: str, labels: tuple[str, ...]) -> int:
        num = len(self.issues) + 1
        self.issues.append({"number": num, "title": title, "body": body, "labels": list(labels)})
        return num

    def open_revert_pr(self, sha: str, run_url: str) -> int:
        num = len(self.reverts) + 1
        self.reverts.append({"number": num, "sha": sha, "run_url": run_url})
        return num


class GhForge:
    def _gh(self, *args: str) -> str:
        return subprocess.run(["gh", *args], check=True, capture_output=True, text=True).stdout

    def open_or_update_pr(self, *, branch: str, title: str, body: str, labels: tuple[str, ...], auto_merge: bool) -> int:
        existing = json.loads(
            self._gh("pr", "list", "--head", branch, "--state", "open", "--json", "number", "--limit", "1") or "[]"
        )
        if existing:
            num = int(existing[0]["number"])
            self._gh("pr", "edit", str(num), "--title", title, "--body", body)
        else:
            for lbl in labels:
                self._gh("label", "create", lbl, "--force")
            args = ["pr", "create", "--base", "main", "--head", branch, "--title", title, "--body", body]
            for lbl in labels:
                args += ["--label", lbl]
            url = self._gh(*args).strip()
            num = int(url.rstrip("/").rsplit("/", 1)[-1])
        if auto_merge:
            subprocess.run(["gh", "pr", "merge", str(num), "--auto", "--squash"], check=False)
        else:
            subprocess.run(["gh", "pr", "merge", str(num), "--disable-auto"], check=False)
        return num

    def open_or_update_issue(self, *, title: str, body: str, labels: tuple[str, ...]) -> int:
        primary = labels[0] if labels else "cef-update"
        existing = json.loads(
            self._gh("issue", "list", "--label", primary, "--state", "open", "--json", "number,title", "--limit", "5")
            or "[]"
        )
        for item in existing:
            if item.get("title") == title:
                num = int(item["number"])
                self._gh("issue", "edit", str(num), "--body", body)
                return num
        for lbl in labels:
            self._gh("label", "create", lbl, "--force")
        args = ["issue", "create", "--title", title, "--body", body]
        for lbl in labels:
            args += ["--label", lbl]
        url = self._gh(*args).strip()
        return int(url.rstrip("/").rsplit("/", 1)[-1])

    def open_revert_pr(self, sha: str, run_url: str) -> int:
        branch = f"bot/revert-{sha[:7]}"
        subprocess.run(["git", "checkout", "-B", branch, "origin/main"], check=True)
        subprocess.run(["git", "revert", "--no-edit", sha], check=True)
        subprocess.run(["git", "push", "-u", "origin", branch], check=True)
        return self.open_or_update_pr(
            branch=branch,
            title=f"revert: restore green main after {sha[:7]}",
            body=f"Check failed on main after bot merge `{sha}` ({run_url}).",
            labels=("needs-human-review",),
            auto_merge=False,
        )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=pathlib.Path, default=ROOT)
    parser.add_argument("--replay", type=pathlib.Path, default=None, help="JSON fixture with index/crate/chrome samples")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)

    pins = json.loads((args.root / "pins.json").read_text(encoding="utf-8"))
    if args.replay is not None:
        fixture = json.loads(args.replay.read_text(encoding="utf-8"))
        now = _parse_iso(fixture.get("now")) or datetime.datetime.now(datetime.UTC)
        actions = classify(
            pins,
            index=fixture.get("index"),
            crate=fixture.get("crate"),
            chrome_stable=fixture.get("chrome_stable"),
            chrome_extended=fixture.get("chrome_extended"),
            now=now,
        )
    else:
        now = datetime.datetime.now(datetime.UTC)
        actions = classify(
            pins,
            index=cef_watch.fetch_json(cef_watch.INDEX_URL),
            crate=cef_watch.fetch_json(cef_watch.CRATE_URL),
            chrome_stable=cef_watch.fetch_json(CHROME_STABLE_URL),
            chrome_extended=cef_watch.fetch_json(CHROME_EXTENDED_URL),
            now=now,
        )

    if not actions:
        print(f"cef-bump: up to date with CEF {pins['cef_version']}")
        return 0

    for action in actions:
        print(
            f"cef-bump: kind={action.kind} level={action.level} "
            f"auto_merge={action.auto_merge} title={action.title!r}"
        )
    if args.dry_run:
        return 0

    forge = GhForge()
    for action in actions:
        if action.kind in ("chrome-gap", "cef-without-crate", "major-beta"):
            if action.kind == "cef-without-crate" and not action.details.get("escalate"):
                continue
            body = json.dumps(action.details, indent=2)
            forge.open_or_update_issue(title=action.title, body=f"```json\n{body}\n```", labels=action.labels)
    return 0


if __name__ == "__main__":
    sys.exit(main())
