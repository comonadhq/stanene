#!/usr/bin/env python3
"""Weekly Zed/gpui revision bump bot using git apply --3way."""

from __future__ import annotations

import argparse
import dataclasses
import json
import pathlib
import subprocess
import sys
import tempfile
from typing import Any

ROOT = pathlib.Path(__file__).resolve().parent.parent
ZED_URL = "https://github.com/zed-industries/zed.git"
BRANCH = "bot/zed-bump"


@dataclasses.dataclass
class ZedBumpResult:
    status: str
    target_rev: str
    pr_number: int | None = None
    issue_number: int | None = None
    rejected_patches: list[tuple[str, str]] = dataclasses.field(default_factory=list)


def gpui_patches(root: pathlib.Path) -> list[pathlib.Path]:
    return sorted((root / "patches").glob("gpui-*.patch"))


def resolve_remote_head(repo_url: str = ZED_URL, ref: str = "HEAD") -> str:
    out = subprocess.run(
        ["git", "ls-remote", repo_url, ref],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    if not out:
        raise RuntimeError(f"could not resolve {ref} from {repo_url}")
    return out.splitlines()[0].split()[0]


def test_apply_patches(
    zed_source: str,
    target_rev: str,
    patches: list[pathlib.Path],
) -> list[tuple[str, str]]:
    """Clone zed_source at target_rev and try git apply --3way for every gpui patch."""
    rejected: list[tuple[str, str]] = []
    with tempfile.TemporaryDirectory(prefix="stanene-zed-bump-") as tmp:
        dest = pathlib.Path(tmp) / "zed"
        clone_cmd = ["git", "clone", "--no-checkout", zed_source, str(dest)]
        if zed_source.startswith(("http://", "https://")):
            clone_cmd.insert(2, "--filter=blob:none")
        subprocess.run(clone_cmd, check=True, capture_output=True, text=True)
        subprocess.run(["git", "-C", str(dest), "checkout", "--quiet", target_rev], check=True)
        for patch in patches:
            proc = subprocess.run(
                ["git", "-C", str(dest), "apply", "--3way", str(patch)],
                check=False,
                capture_output=True,
                text=True,
            )
            if proc.returncode != 0:
                detail = (proc.stderr or proc.stdout).strip()
                rejected.append((patch.name, detail))
                subprocess.run(
                    ["git", "-C", str(dest), "reset", "--hard", target_rev],
                    check=False,
                    capture_output=True,
                )
    return rejected


def run_zed_bump(
    root: pathlib.Path,
    zed_source: str,
    target_rev: str,
    forge: Any,
    *,
    write_pins: bool = True,
) -> ZedBumpResult:
    pins_path = root / "pins.json"
    pins = json.loads(pins_path.read_text(encoding="utf-8"))
    current = pins["zed_rev"]
    if current == target_rev:
        return ZedBumpResult(status="up-to-date", target_rev=target_rev)

    patches = gpui_patches(root)
    rejected = test_apply_patches(zed_source, target_rev, patches)
    if rejected:
        sections = [f"### `{name}`\n\n```\n{detail}\n```" for name, detail in rejected]
        body = (
            f"Automated gpui bump from `{current[:12]}` to `{target_rev[:12]}` "
            f"failed `git apply --3way` on {len(rejected)} patch(es).\n\n"
            + "\n\n".join(sections)
        )
        issue = forge.open_or_update_issue(
            title=f"Zed bump blocked at {target_rev[:12]}",
            body=body,
            labels=("zed-bump", "engine-change"),
        )
        return ZedBumpResult(
            status="rejected",
            target_rev=target_rev,
            issue_number=issue,
            rejected_patches=rejected,
        )

    if write_pins:
        pins["zed_rev"] = target_rev
        pins_path.write_text(json.dumps(pins, indent=2) + "\n", encoding="utf-8")

    pr = forge.open_or_update_pr(
        branch=BRANCH,
        title=f"chore(zed): bump vendored gpui to {target_rev[:12]}",
        body=(
            f"Updates `pins.json` `zed_rev` from `{current}` to `{target_rev}`.\n"
            f"All {len(patches)} `patches/gpui-*.patch` files applied cleanly with `git apply --3way`."
        ),
        labels=("zed-bump", "engine-change"),
        auto_merge=False,
    )
    return ZedBumpResult(status="pr-opened", target_rev=target_rev, pr_number=pr)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=pathlib.Path, default=ROOT)
    parser.add_argument("--zed-repo", default=ZED_URL)
    parser.add_argument("--target-rev", default=None)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)

    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import cef_bump

    target_rev = args.target_rev or resolve_remote_head(args.zed_repo)
    forge = cef_bump.DryRunForge() if args.dry_run else cef_bump.GhForge()
    res = run_zed_bump(args.root, args.zed_repo, target_rev, forge, write_pins=not args.dry_run)
    print(f"zed-bump: status={res.status} target={res.target_rev[:12]} pr={res.pr_number} issue={res.issue_number}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
