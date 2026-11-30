#!/usr/bin/env python3
"""Automated CEF and Chromium bump classifier, pin updater, and PR/issue manager."""

from __future__ import annotations

import argparse
import base64
import dataclasses
import datetime
import json
import os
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
BOT_NAME = "Stanene Bot"
BOT_EMAIL = "bot@stanene.comonad.co.uk"
BOT_COMMIT_PREFIXES = ("chore(cef):", "feat(cef):", "chore(zed):", "Sync upstream")
MERGE_BOT_PR_RE = re.compile(r"^Merge pull request #\d+ from [^/\s]+/(bot/|sync/)")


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


def _crate_key(ver: str) -> tuple[tuple[int, ...], tuple[int, ...]]:
    crate_part, _, cef_part = ver.partition("+")
    return (cef_watch.numbers(cef_part), cef_watch.numbers(crate_part))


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
    return sorted(found, key=_crate_key, reverse=True)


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
                        "chromium_version": (
                            build.chromium_version
                            if build
                            else (pinned_chromium if target_cef == pinned_cef else "")
                        ),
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


def git_auth_args() -> list[str]:
    token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN") or ""
    if not token:
        return []
    encoded = base64.b64encode(f"x-access-token:{token}".encode("ascii")).decode("ascii")
    return ["-c", f"http.https://github.com/.extraheader=AUTHORIZATION: basic {encoded}"]


def _run_git(root: pathlib.Path, args: list[str], *, use_auth: bool = False) -> str:
    cmd = ["git", "-C", str(root)]
    if use_auth:
        cmd.extend(git_auth_args())
    cmd.extend(args)
    proc = subprocess.run(cmd, check=False, capture_output=True, text=True)
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout).strip()
        raise RuntimeError(f"git {' '.join(args)} failed (exit {proc.returncode}): {detail}")
    return proc.stdout


def git_checkout_branch(root: pathlib.Path, branch: str, *, base_ref: str = "origin/main") -> None:
    if base_ref.startswith("origin/"):
        remote_branch = base_ref.removeprefix("origin/")
        _run_git(root, ["fetch", "origin", remote_branch], use_auth=True)
    _run_git(root, ["checkout", "-B", branch, base_ref])


def git_push_branch(root: pathlib.Path, branch: str) -> None:
    if not branch.startswith("bot/"):
        raise ValueError(f"refusing to force-push non-bot branch: {branch!r}")
    _run_git(root, ["push", "--force", "-u", "origin", branch], use_auth=True)


def remote_branch_exists(root: pathlib.Path, branch: str) -> bool:
    out = _run_git(root, ["ls-remote", "--heads", "origin", branch], use_auth=True).strip()
    return bool(out)


def should_preserve_major_branch(
    root: pathlib.Path,
    branch: str,
    target_crate: str,
    *,
    base_ref: str = "origin/main",
) -> bool:
    if not remote_branch_exists(root, branch):
        return False
    if base_ref.startswith("origin/"):
        _run_git(root, ["fetch", "origin", base_ref.removeprefix("origin/")], use_auth=True)
    _run_git(root, ["fetch", "origin", branch], use_auth=True)
    ahead_out = _run_git(root, ["rev-list", "--count", f"{base_ref}..origin/{branch}"]).strip()
    if int(ahead_out or "0") > 1:
        return True
    try:
        remote_pins = json.loads(_run_git(root, ["show", f"origin/{branch}:pins.json"]))
    except (RuntimeError, json.JSONDecodeError):
        return True
    return remote_pins.get("cef_crate") == target_crate


def git_commit_and_push(
    root: pathlib.Path,
    branch: str,
    files: list[str],
    message: str,
) -> None:
    _run_git(root, ["add", "--", *files])
    diff_check = subprocess.run(
        ["git", "-C", str(root), "diff", "--cached", "--quiet"],
        check=False,
    )
    if diff_check.returncode != 0:
        _run_git(
            root,
            [
                "-c",
                f"user.name={BOT_NAME}",
                "-c",
                f"user.email={BOT_EMAIL}",
                "commit",
                "-m",
                message,
            ],
        )
    git_push_branch(root, branch)


def revert_commit_on_branch(root: pathlib.Path, sha: str, *, base_ref: str = "origin/main") -> str:
    branch = f"bot/revert-{sha[:7]}"
    git_checkout_branch(root, branch, base_ref=base_ref)
    parents_out = _run_git(root, ["rev-list", "--parents", "-n", "1", sha]).strip()
    is_merge = len(parents_out.split()) > 2
    revert_args = ["revert", "--no-edit"]
    if is_merge:
        revert_args.extend(["-m", "1"])
    revert_args.append(sha)
    _run_git(
        root,
        ["-c", f"user.name={BOT_NAME}", "-c", f"user.email={BOT_EMAIL}", *revert_args],
    )
    return branch


def check_main_revert(
    forge: Any,
    main_runs: list[dict[str, Any]],
    bot_prefixes: tuple[str, ...] = ("bot/", "sync/"),
) -> int | None:
    """Open 1 revert PR if the latest main Check failed on a bot-merged commit."""
    if not main_runs:
        return None
    latest = main_runs[0]
    if latest.get("conclusion") != "failure":
        return None
    head_sha = latest.get("headSha", "")
    pr_branch = latest.get("headBranch", "")
    commit_msg = latest.get("commitMessage", "")
    display_title = latest.get("displayTitle", "")
    is_bot_commit = (
        pr_branch.startswith(bot_prefixes)
        or commit_msg.startswith(BOT_COMMIT_PREFIXES)
        or display_title.startswith(BOT_COMMIT_PREFIXES)
        or bool(MERGE_BOT_PR_RE.match(commit_msg))
        or bool(MERGE_BOT_PR_RE.match(display_title))
    )
    if not head_sha or not is_bot_commit:
        return None
    return forge.open_revert_pr(head_sha, latest.get("url", ""))


def fetch_latest_main_runs(root: pathlib.Path = ROOT) -> list[dict[str, Any]]:
    proc = subprocess.run(
        [
            "gh",
            "run",
            "list",
            "--workflow",
            "ci.yml",
            "--branch",
            "main",
            "--limit",
            "1",
            "--json",
            "conclusion,headSha,headBranch,url,displayTitle",
        ],
        check=False,
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0 or not proc.stdout.strip():
        return []
    runs = json.loads(proc.stdout)
    for run in runs:
        sha = run.get("headSha") or ""
        if sha and not run.get("commitMessage"):
            msg_proc = subprocess.run(
                ["git", "-C", str(root), "show", "-s", "--format=%s", sha],
                check=False,
                capture_output=True,
                text=True,
            )
            if msg_proc.returncode == 0 and msg_proc.stdout.strip():
                run["commitMessage"] = msg_proc.stdout.strip()
    return runs


def resolve_full_cef_commit(short_sha: str, commit_map: dict[str, str] | None = None) -> str | None:
    if commit_map and short_sha in commit_map:
        candidate = commit_map[short_sha]
        return candidate if re.match(r"^[0-9a-f]{40}$", candidate) else None
    if re.match(r"^[0-9a-f]{40}$", short_sha):
        return short_sha
    if not short_sha:
        return None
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
    return None


class DryRunForge:
    def __init__(self) -> None:
        self.prs: list[dict[str, Any]] = []
        self.issues: list[dict[str, Any]] = []
        self.reverts: list[dict[str, Any]] = []

    def open_or_update_pr(self, *, branch: str, title: str, body: str, labels: tuple[str, ...], auto_merge: bool) -> int:
        for pr in self.prs:
            if pr["branch"] == branch:
                pr.update({"title": title, "body": body, "labels": list(labels), "auto_merge": auto_merge})
                return int(pr["number"])
        num = len(self.prs) + 1
        self.prs.append(
            {"number": num, "branch": branch, "title": title, "body": body, "labels": list(labels), "auto_merge": auto_merge}
        )
        return num

    def open_or_update_issue(
        self,
        *,
        title: str,
        body: str,
        labels: tuple[str, ...],
        marker: str | None = None,
        search_label: str = "cef-update",
    ) -> int:
        full_body = f"{body}\n\n{marker}" if marker and marker not in body else body
        for issue in self.issues:
            if (marker and marker in issue["body"]) or issue["title"] == title:
                merged_labels = list(dict.fromkeys([*issue["labels"], *labels]))
                issue.update({"title": title, "body": full_body, "labels": merged_labels, "search_label": search_label})
                return int(issue["number"])
        num = len(self.issues) + 1
        self.issues.append(
            {
                "number": num,
                "title": title,
                "body": full_body,
                "labels": list(labels),
                "search_label": search_label,
            }
        )
        return num

    def open_revert_pr(self, sha: str, run_url: str) -> int:
        num = len(self.reverts) + 1
        self.reverts.append({"number": num, "sha": sha, "run_url": run_url})
        return num


class GhForge:
    def __init__(self, root: pathlib.Path = ROOT) -> None:
        self.root = root

    def _gh(self, *args: str) -> str:
        return subprocess.run(["gh", *args], check=True, capture_output=True, text=True).stdout

    def _ensure_labels(self, labels: tuple[str, ...]) -> None:
        for lbl in labels:
            self._gh("label", "create", lbl, "--force")

    def open_or_update_pr(self, *, branch: str, title: str, body: str, labels: tuple[str, ...], auto_merge: bool) -> int:
        existing = json.loads(
            self._gh(
                "pr",
                "list",
                "--head",
                branch,
                "--state",
                "open",
                "--json",
                "number,autoMergeRequest,labels",
                "--limit",
                "1",
            )
            or "[]"
        )
        self._ensure_labels(labels)
        has_auto = False
        if existing:
            item = existing[0]
            num = int(item["number"])
            has_auto = bool(item.get("autoMergeRequest"))
            current_labels = {lbl.get("name", "") for lbl in item.get("labels", [])}
            edit_args = ["pr", "edit", str(num), "--title", title, "--body", body]
            for lbl in labels:
                if lbl not in current_labels:
                    edit_args.extend(["--add-label", lbl])
            self._gh(*edit_args)
        else:
            args = ["pr", "create", "--base", "main", "--head", branch, "--title", title, "--body", body]
            for lbl in labels:
                args += ["--label", lbl]
            url = self._gh(*args).strip()
            num = int(url.rstrip("/").rsplit("/", 1)[-1])

        self._gh("workflow", "run", "ci.yml", "--ref", branch)

        if auto_merge and not has_auto:
            proc = subprocess.run(
                ["gh", "pr", "merge", str(num), "--auto", "--squash"],
                check=False,
                capture_output=True,
                text=True,
            )
            if proc.returncode != 0:
                detail = (proc.stderr or proc.stdout).strip()
                if "auto merge is not allowed" in detail.lower() or "auto-merge is not enabled" in detail.lower():
                    print(f"warning: could not enable auto-merge on PR #{num}: {detail}", file=sys.stderr)
                else:
                    raise RuntimeError(f"gh pr merge --auto failed on PR #{num}: {detail}")
        elif not auto_merge and has_auto:
            self._gh("pr", "merge", str(num), "--disable-auto")
        return num

    def open_or_update_issue(
        self,
        *,
        title: str,
        body: str,
        labels: tuple[str, ...],
        marker: str | None = None,
        search_label: str = "cef-update",
    ) -> int:
        full_body = f"{body}\n\n{marker}" if marker and marker not in body else body
        self._ensure_labels(labels)
        existing = json.loads(
            self._gh(
                "issue",
                "list",
                "--label",
                search_label,
                "--state",
                "open",
                "--json",
                "number,title,body,labels",
                "--limit",
                "100",
            )
            or "[]"
        )
        match = None
        if marker:
            for item in existing:
                if marker in (item.get("body") or ""):
                    match = item
                    break
        if match is None:
            for item in existing:
                if item.get("title") == title:
                    match = item
                    break
        if match is not None:
            num = int(match["number"])
            current_labels = {lbl.get("name", "") for lbl in match.get("labels", [])}
            edit_args = ["issue", "edit", str(num), "--title", title, "--body", full_body]
            for lbl in labels:
                if lbl not in current_labels:
                    edit_args.extend(["--add-label", lbl])
            self._gh(*edit_args)
            return num

        args = ["issue", "create", "--title", title, "--body", full_body]
        for lbl in labels:
            args += ["--label", lbl]
        url = self._gh(*args).strip()
        return int(url.rstrip("/").rsplit("/", 1)[-1])

    def open_revert_pr(self, sha: str, run_url: str) -> int:
        branch = revert_commit_on_branch(self.root, sha)
        git_push_branch(self.root, branch)
        return self.open_or_update_pr(
            branch=branch,
            title=f"revert: restore green main after {sha[:7]}",
            body=f"Check failed on main after bot merge `{sha}` ({run_url}).",
            labels=("needs-human-review",),
            auto_merge=False,
        )


def update_cef_lockfile(root: pathlib.Path, cef_crate: str) -> None:
    for package in ("cef", "cef-dll-sys"):
        subprocess.run(
            ["cargo", "update", "-p", package, "--precise", cef_crate],
            cwd=root,
            check=True,
        )


def execute_actions(
    root: pathlib.Path,
    pins: dict[str, str],
    actions: list[Action],
    forge: Any,
    *,
    dry_run: bool = False,
    commit_and_push: bool = False,
    run_cargo_update: bool = True,
    base_ref: str = "origin/main",
    commit_map: dict[str, str] | None = None,
) -> list[dict[str, Any]]:
    """Apply pin updates, push bot PR branches, and open or update PRs and issues."""
    results: list[dict[str, Any]] = []
    pinned_major = cef_watch.numbers(pins["cef_version"])[0]

    for action in actions:
        if action.kind in ("crate-patch", "major"):
            is_major = action.kind == "major"
            branch = f"bot/cef-major-{action.details['cef_major']}" if is_major else "bot/cef-patch"
            cef_crate = action.details["cef_crate"]
            cef_version = action.details["cef_version"]
            if cef_version == pins["cef_version"]:
                chromium_version = action.details.get("chromium_version") or pins["chromium_version"]
                cef_commit = (
                    resolve_full_cef_commit(action.details.get("cef_short_commit", ""), commit_map=commit_map)
                    or pins["cef_commit"]
                )
            else:
                chromium_version = action.details.get("chromium_version", "")
                cef_commit = resolve_full_cef_commit(
                    action.details.get("cef_short_commit", ""),
                    commit_map=commit_map,
                )
                if (
                    not chromium_version
                    or len(chromium_version.split(".")) != 4
                    or chromium_version.split(".")[0] != cef_version.split(".")[0]
                    or not cef_commit
                    or cef_commit == pins["cef_commit"]
                ):
                    print(
                        f"cef-bump: deferring {branch}; incomplete CEF metadata for {cef_version} "
                        f"(chromium={chromium_version!r}, commit={cef_commit!r})",
                        file=sys.stderr,
                    )
                    results.append({"kind": action.kind, "branch": branch, "status": "deferred-metadata"})
                    continue

            if not dry_run and is_major and commit_and_push and should_preserve_major_branch(
                root, branch, cef_crate, base_ref=base_ref
            ):
                results.append({"kind": action.kind, "branch": branch, "status": "preserved"})
                continue

            current_pins = pins
            if not dry_run:
                if commit_and_push:
                    git_checkout_branch(root, branch, base_ref=base_ref)
                    current_pins = json.loads((root / "pins.json").read_text(encoding="utf-8"))
                    base_major = cef_watch.numbers(current_pins["cef_version"])[0]
                    target_major = cef_watch.numbers(cef_version)[0]
                    is_upgrade = (
                        (target_major > base_major if is_major else target_major == base_major)
                        and _crate_key(cef_crate) > _crate_key(current_pins["cef_crate"])
                        and (cef_version == current_pins["cef_version"] or cef_commit != current_pins["cef_commit"])
                    )
                    if not is_upgrade:
                        results.append({"kind": action.kind, "branch": branch, "status": "stale-target"})
                        continue
                apply_pin_update(
                    root,
                    cef_crate=cef_crate,
                    cef_version=cef_version,
                    cef_commit=cef_commit,
                    chromium_version=chromium_version,
                    update_cargo_toml=is_major,
                )
                changed_files = ["pins.json"]
                if is_major:
                    changed_files.append("Cargo.toml")
                if run_cargo_update:
                    update_cef_lockfile(root, cef_crate)
                    changed_files.append("Cargo.lock")
                if commit_and_push:
                    git_commit_and_push(root, branch, changed_files, action.title)

            body = (
                f"Automated CEF bump (`{action.kind}`, level `{action.level}`).\n\n"
                f"- `cef_crate`: `{current_pins['cef_crate']}` -> `{cef_crate}`\n"
                f"- `cef_version`: `{current_pins['cef_version']}` -> `{cef_version}`\n"
                f"- `chromium_version`: `{current_pins['chromium_version']}` -> `{chromium_version}`\n"
                f"- `cef_commit`: `{cef_commit}`\n"
            )
            num = forge.open_or_update_pr(
                branch=branch,
                title=action.title,
                body=body,
                labels=action.labels,
                auto_merge=action.auto_merge,
            )
            results.append({"kind": action.kind, "branch": branch, "pr": num})
        elif action.kind in ("chrome-gap", "cef-without-crate", "major-beta"):
            if action.kind == "cef-without-crate" and not action.details.get("escalate"):
                continue
            body = f"```json\n{json.dumps(action.details, indent=2)}\n```"
            marker = f"<!-- stanene-bot:{action.kind}:{pinned_major} -->"
            num = forge.open_or_update_issue(
                title=action.title,
                body=body,
                labels=action.labels,
                marker=marker,
                search_label="cef-update",
            )
            results.append({"kind": action.kind, "issue": num})

    return results


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=pathlib.Path, default=ROOT)
    parser.add_argument("--replay", type=pathlib.Path, default=None, help="JSON fixture with index/crate/chrome samples")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--skip-main-revert", action="store_true")
    args = parser.parse_args(argv)

    pins = json.loads((args.root / "pins.json").read_text(encoding="utf-8"))
    if args.replay is not None:
        fixture = json.loads(args.replay.read_text(encoding="utf-8"))
        now = _parse_iso(fixture.get("now")) or datetime.datetime.now(datetime.UTC)
        index = fixture.get("index")
        crate = fixture.get("crate")
        chrome_stable = fixture.get("chrome_stable")
        chrome_extended = fixture.get("chrome_extended")
        commit_map = fixture.get("commit_map")
    else:
        now = datetime.datetime.now(datetime.UTC)
        index = cef_watch.fetch_json(cef_watch.INDEX_URL)
        crate = cef_watch.fetch_json(cef_watch.CRATE_URL)
        chrome_stable = cef_watch.fetch_json(CHROME_STABLE_URL)
        chrome_extended = cef_watch.fetch_json(CHROME_EXTENDED_URL)
        commit_map = None
        if index is None and crate is None and chrome_stable is None and chrome_extended is None:
            print("cef-bump: error: all remote version feeds failed", file=sys.stderr)
            return 1

    actions = classify(
        pins,
        index=index,
        crate=crate,
        chrome_stable=chrome_stable,
        chrome_extended=chrome_extended,
        now=now,
    )

    forge: Any = DryRunForge() if args.dry_run else GhForge(args.root)
    if args.replay is None and not args.dry_run and not args.skip_main_revert:
        revert_pr = check_main_revert(forge, fetch_latest_main_runs(args.root))
        if revert_pr is not None:
            print(f"cef-bump: opened revert PR #{revert_pr}")

    if not actions:
        print(f"cef-bump: up to date with CEF {pins['cef_version']}")
        return 0

    for action in actions:
        print(
            f"cef-bump: kind={action.kind} level={action.level} "
            f"auto_merge={action.auto_merge} title={action.title!r}"
        )

    results = execute_actions(
        args.root,
        pins,
        actions,
        forge,
        dry_run=args.dry_run,
        commit_and_push=not args.dry_run,
        run_cargo_update=not args.dry_run and args.replay is None,
        commit_map=commit_map,
    )
    for res in results:
        print(f"cef-bump: applied {json.dumps(res, sort_keys=True)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
