#!/usr/bin/env python3
"""Check that active CEF and Chromium patches apply cleanly with unique hunk context."""

from __future__ import annotations

import argparse
import base64
import json
import pathlib
import re
import subprocess
import sys
import tempfile
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent
USER_AGENT = "stanene-patch-check (CI)"
HUNK_RE = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")


def parse_patch_files(patch_text: str) -> list[tuple[str, list[list[str]]]]:
    """Return [(target_rel_path, [hunk_old_lines, ...])] for modified existing files."""
    files: list[tuple[str, list[list[str]]]] = []
    current_old: str | None = None
    current_hunks: list[list[str]] = []
    in_hunk = False
    hunk_lines: list[str] = []

    def flush_hunk() -> None:
        nonlocal in_hunk, hunk_lines
        if in_hunk and hunk_lines:
            current_hunks.append(hunk_lines)
        in_hunk = False
        hunk_lines = []

    def flush_file() -> None:
        nonlocal current_old, current_hunks
        flush_hunk()
        if current_old is not None:
            files.append((current_old, current_hunks))
        current_old = None
        current_hunks = []

    for line in patch_text.splitlines():
        if line.startswith("diff --git "):
            flush_file()
        elif line.startswith("--- "):
            flush_hunk()
            path = line[4:].strip()
            if path == "/dev/null":
                current_old = None
            elif path.startswith("a/"):
                current_old = path[2:]
            else:
                current_old = path
        elif line.startswith("+++ "):
            continue
        elif HUNK_RE.match(line):
            flush_hunk()
            in_hunk = True
        elif in_hunk and current_old is not None:
            if line.startswith((" ", "-")):
                hunk_lines.append(line[1:])
            elif line.startswith(("+", "\\")):
                continue
    flush_file()
    return files


def count_subsequence_matches(haystack: list[str], needle: list[str]) -> int:
    if not needle or len(needle) > len(haystack):
        return 0
    hits = 0
    limit = len(haystack) - len(needle) + 1
    first = needle[0]
    for i in range(limit):
        if haystack[i] == first and haystack[i : i + len(needle)] == needle:
            hits += 1
    return hits


def check_unique_contexts(patch_text: str, file_contents: dict[str, str]) -> list[str]:
    errors: list[str] = []
    for rel, hunks in parse_patch_files(patch_text):
        if rel not in file_contents:
            errors.append(f"missing upstream file {rel}")
            continue
        source_lines = file_contents[rel].splitlines()
        for idx, hunk in enumerate(hunks, start=1):
            count = count_subsequence_matches(source_lines, hunk)
            if count == 0:
                errors.append(f"{rel} hunk #{idx}: context does not match target file")
            elif count > 1:
                errors.append(f"{rel} hunk #{idx}: ambiguous context matches {count} locations")
    return errors


def _cache_file_path(
    cache_dir: pathlib.Path, kind: str, revision: str, rel_path: str
) -> pathlib.Path:
    rel = pathlib.PurePosixPath(rel_path)
    if rel.is_absolute() or ".." in rel.parts:
        raise ValueError(f"unsafe relative patch path: {rel_path}")
    return cache_dir / kind / revision / pathlib.Path(*rel.parts)


def fetch_cef_file(cef_commit: str, rel_path: str, timeout: int = 30) -> str:
    url = f"https://raw.githubusercontent.com/chromiumembedded/cef/{cef_commit}/{rel_path}"
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8")


def fetch_chromium_file(chromium_version: str, rel_path: str, timeout: int = 30) -> str:
    url = (
        f"https://chromium.googlesource.com/chromium/src/+/refs/tags/"
        f"{chromium_version}/{rel_path}?format=TEXT"
    )
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read()
    return base64.b64decode(raw).decode("utf-8")


def verify_patches(
    patches_dir: pathlib.Path,
    cef_commit: str,
    chromium_version: str,
    *,
    local_tree: pathlib.Path | None = None,
    cache_dir: pathlib.Path | None = None,
) -> list[str]:
    errors: list[str] = []
    patches = sorted(patches_dir.glob("*.patch"))
    if not patches:
        return [f"no .patch files found in {patches_dir}"]

    cache: dict[tuple[str, str], str] = {}
    for patch_path in patches:
        name = patch_path.name
        if name.startswith("cef-"):
            kind = "cef"
        elif name.startswith("chromium-"):
            kind = "chromium"
        else:
            errors.append(f"unsupported patch prefix: {name}")
            continue

        patch_text = patch_path.read_text(encoding="utf-8")
        targets = parse_patch_files(patch_text)
        contents: dict[str, str] = {}
        revision = cef_commit if kind == "cef" else chromium_version
        for rel, _ in targets:
            key = (kind, rel)
            if key in cache:
                contents[rel] = cache[key]
                continue
            try:
                if local_tree is not None:
                    src = local_tree / kind / rel
                    text = src.read_text(encoding="utf-8")
                else:
                    cached = (
                        _cache_file_path(cache_dir, kind, revision, rel)
                        if cache_dir is not None
                        else None
                    )
                    if cached is not None and cached.is_file():
                        text = cached.read_text(encoding="utf-8")
                    else:
                        if kind == "cef":
                            text = fetch_cef_file(cef_commit, rel)
                        else:
                            text = fetch_chromium_file(chromium_version, rel)
                        if cached is not None:
                            cached.parent.mkdir(parents=True, exist_ok=True)
                            tmp_file = cached.with_name(f"{cached.name}.tmp")
                            tmp_file.write_text(text, encoding="utf-8")
                            tmp_file.replace(cached)
                cache[key] = text
                contents[rel] = text
            except (OSError, ValueError) as exc:
                errors.append(f"{name}: failed to load {kind}/{rel}: {exc}")
                continue

        with tempfile.TemporaryDirectory(prefix="stanene-patch-check-") as tmp:
            repo = pathlib.Path(tmp)
            subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
            for rel, text in contents.items():
                dest = repo / rel
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_text(text, encoding="utf-8")
            proc = subprocess.run(
                ["git", "apply", "--check", str(patch_path.resolve())],
                cwd=repo,
                check=False,
                capture_output=True,
                text=True,
            )
            if proc.returncode != 0:
                detail = (proc.stderr or proc.stdout).strip()
                errors.append(f"{name}: git apply --check failed: {detail}")

        for ctx_err in check_unique_contexts(patch_text, contents):
            errors.append(f"{name}: {ctx_err}")

    return errors


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=pathlib.Path, default=ROOT)
    parser.add_argument("--cef-commit", default=None)
    parser.add_argument("--chromium-version", default=None)
    parser.add_argument("--local-tree", type=pathlib.Path, default=None)
    parser.add_argument("--cache-dir", type=pathlib.Path, default=None)
    args = parser.parse_args(argv)

    pins = json.loads((args.root / "pins.json").read_text(encoding="utf-8"))
    cef_commit = args.cef_commit or pins["cef_commit"]
    chromium_version = args.chromium_version or pins["chromium_version"]
    errors = verify_patches(
        args.root / "patches/cef",
        cef_commit,
        chromium_version,
        local_tree=args.local_tree,
        cache_dir=args.cache_dir,
    )
    if errors:
        for err in errors:
            print(f"patch-check: {err}", file=sys.stderr)
        return 1
    print(f"patch-check: OK (cef={cef_commit[:7]}, chromium={chromium_version})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
