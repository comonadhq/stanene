#!/usr/bin/env python3
"""Fail-open changed-path classifier for CI jobs. Never gates name-gate."""

from __future__ import annotations

import argparse
import json
import pathlib
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent

INERT_PREFIXES = ("docs/",)
INERT_FILES = {"README.md", "AGENTS.md", "CLAUDE.md", ".gitignore"}
MACOS_PREFIXES = ("app/", "crates/", "xtask/", "patches/", "scripts/", "licenses/")
MACOS_FILES = {"Cargo.toml", "Cargo.lock", "pins.json", "rust-toolchain.toml", "deny.toml", "justfile"}
RELEASE_PREFIXES = ("xtask/", "patches/")
RELEASE_FILES = {
    "Cargo.toml",
    "Cargo.lock",
    "pins.json",
    "scripts/bench_budget.py",
    "docs/benchmarks/budgets.json",
}
WEBSITE_PREFIXES = ("website/",)
ALL_PREFIXES = (".github/", ".astack/", ".claude/")


def classify_paths(paths: list[str], *, force_all: bool = False) -> dict[str, bool]:
    """Map changed paths to job flags. Unknown paths fail open and run all jobs."""
    if force_all or not paths:
        return {"run_macos": True, "run_website": True, "run_release_smoke": True}

    run_macos = False
    run_website = False
    run_release_smoke = False

    for raw in paths:
        path = raw.strip()
        while path.startswith("./"):
            path = path[2:]
        if not path:
            continue
        if path.startswith(ALL_PREFIXES):
            return {"run_macos": True, "run_website": True, "run_release_smoke": True}
        if path.startswith(RELEASE_PREFIXES) or path in RELEASE_FILES:
            run_macos = True
            run_release_smoke = True
            continue
        if path.startswith(INERT_PREFIXES) or path in INERT_FILES or (
            "/" not in path and not path.startswith(".") and path.endswith(".md")
        ):
            continue
        matched = False
        if path.startswith(WEBSITE_PREFIXES):
            run_website = True
            matched = True
        if path.startswith(MACOS_PREFIXES) or path in MACOS_FILES:
            run_macos = True
            matched = True
        if not matched:
            return {"run_macos": True, "run_website": True, "run_release_smoke": True}

    return {
        "run_macos": run_macos,
        "run_website": run_website,
        "run_release_smoke": run_release_smoke,
    }


def changed_paths_from_git(base_ref: str, head_ref: str = "HEAD", cwd: pathlib.Path = ROOT) -> list[str]:
    proc = subprocess.run(
        ["git", "-C", str(cwd), "diff", "--name-only", f"{base_ref}...{head_ref}"],
        check=False,
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        return []
    return [line.strip() for line in proc.stdout.splitlines() if line.strip()]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", default=None)
    parser.add_argument("--head", default="HEAD")
    parser.add_argument("--force-all", action="store_true")
    parser.add_argument("--github-output", type=pathlib.Path, default=None)
    parser.add_argument("paths", nargs="*")
    args = parser.parse_args(argv)

    paths = list(args.paths)
    if not paths and args.base and not args.force_all:
        paths = changed_paths_from_git(args.base, args.head)
    result = classify_paths(paths, force_all=args.force_all)

    if args.github_output is not None:
        with args.github_output.open("a", encoding="utf-8") as fh:
            for key, val in result.items():
                fh.write(f"{key}={'true' if val else 'false'}\n")
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
