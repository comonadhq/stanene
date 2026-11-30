#!/usr/bin/env python3
"""Hashed name gate, GPL/credit/source invariant checker, workflow linter, and mirror scanner."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import pathlib
import re
import subprocess
import sys
from typing import Any

ROOT = pathlib.Path(__file__).resolve().parent.parent

HASH_MANIFEST: dict[str, Any] = {
    "version": 1,
    "entries": [
        {
            "length": 5,
            "word_start": False,
            "sha256": "4fa1a13ac468ac495f3390e859d76d5e8ef49806815b45a21de7711bcc624194",
        },
        {
            "length": 4,
            "word_start": True,
            "sha256": "14ea6507645c2ba7e973ea87444bf0470fc2e1f4b64f4f692f736acf9a4dec8a",
        },
        {
            "length": 15,
            "word_start": False,
            "sha256": "9e9a720dc5b30d188e8d85dd21b26a4244cf2b6897dab688be82c17c3b80ce5a",
        },
    ],
    "tree_only_entries": [
        {
            "length": 9,
            "word_start": False,
            "sha256": "b90f1a3eae889b7fe712ae79ddb705272f201334ebab14f9f9bc93a2f6492afd",
        }
    ],
}

CREDIT_START = "<!-- " + "upstream-credit" + " -->"
CREDIT_END = "<!-- " + "/upstream-credit" + " -->"
EXPECTED_LICENSE_SHA256 = "3972dc9744f6499f0f9b2dbf76696f2ae7ad8af9b23dde66d6af86c9dfb36986"
EXPECTED_SOURCE_URL = "https://github.com/vahaah/stanene"
EXPECTED_CREDIT_ALLOWLIST_COUNT = 3
ASCII_RUN_RE = re.compile(r"[a-z]+")
CAMEL_SPLIT_RE = re.compile(r"(?<=[a-z])(?=[A-Z])")
SKIP_DIRS = {".git", "target", "vendor", "node_modules", ".astro", "dist", "__pycache__"}
USES_RE = re.compile(r"""^\s*-?\s*uses:\s*['"]?([^\s#'"]+)['"]?(?:\s*(#.*))?$""")
HEX40_USES_RE = re.compile(r"^[^@]+@[0-9a-f]{40}$")
APP_WORKFLOWS_WRITE_RE = re.compile(r"""permission-workflows\s*:\s*['"]?write['"]?""")
WORKFLOWS_WRITE_RE = re.compile(r"""(?:^|[{,\s])['"]?workflows['"]?\s*:\s*['"]?write['"]?""", re.MULTILINE)
SECRETS_REF_RE = re.compile(r"\bsecrets\.[A-Za-z_][A-Za-z0-9_]*")


def _all_entries(manifest: dict[str, Any], *, include_tree_only: bool = True) -> list[dict[str, Any]]:
    entries = list(manifest.get("entries") or [])
    if include_tree_only:
        entries.extend(manifest.get("tree_only_entries") or [])
    return entries


def validate_manifest(manifest: dict[str, Any]) -> None:
    entries = _all_entries(manifest, include_tree_only=True)
    if not entries:
        raise ValueError("hash manifest is missing or empty")
    for entry in entries:
        length = entry.get("length")
        digest = entry.get("sha256")
        if not isinstance(length, int) or length <= 0:
            raise ValueError(f"invalid hash manifest entry length: {entry!r}")
        if not isinstance(digest, str) or not re.match(r"^[0-9a-f]{64}$", digest):
            raise ValueError(f"invalid hash manifest entry sha256: {entry!r}")


def scan_text_hashed(
    text: str,
    manifest: dict[str, Any] = HASH_MANIFEST,
    *,
    include_tree_only: bool = True,
    split_camel_case: bool = False,
    memo: dict[str, str] | None = None,
) -> list[tuple[int, str]]:
    """Scan text against hashed word windows. Returns [(char_offset, sha256)]."""
    validate_manifest(manifest)
    entries = _all_entries(manifest, include_tree_only=include_tree_only)
    by_len_any: dict[int, set[str]] = {}
    by_len_start: dict[int, set[str]] = {}
    for entry in entries:
        target = by_len_start if entry.get("word_start") else by_len_any
        target.setdefault(entry["length"], set()).add(entry["sha256"])

    lengths = sorted(set(by_len_any) | set(by_len_start))
    cache = memo if memo is not None else {}
    prepared = CAMEL_SPLIT_RE.sub(" ", text) if split_camel_case else text
    lower = prepared.lower()
    hits: list[tuple[int, str]] = []

    for match in ASCII_RUN_RE.finditer(lower):
        seg = match.group(0)
        seg_start = match.start()
        seg_len = len(seg)
        for length in lengths:
            if seg_len < length:
                continue
            start_hashes = by_len_start.get(length)
            if start_hashes:
                prefix = seg[:length]
                digest = cache.get(prefix)
                if digest is None:
                    digest = hashlib.sha256(prefix.encode("ascii")).hexdigest()
                    cache[prefix] = digest
                if digest in start_hashes:
                    hits.append((seg_start, digest))
            any_hashes = by_len_any.get(length)
            if any_hashes:
                for i in range(seg_len - length + 1):
                    sub = seg[i : i + length]
                    digest = cache.get(sub)
                    if digest is None:
                        digest = hashlib.sha256(sub.encode("ascii")).hexdigest()
                        cache[sub] = digest
                    if digest in any_hashes:
                        hits.append((seg_start + i, digest))
    return hits


def scan_binary_bytes(
    data: bytes,
    manifest: dict[str, Any] = HASH_MANIFEST,
    *,
    split_camel_case: bool = False,
    memo: dict[str, str] | None = None,
) -> list[tuple[int, str]]:
    """Scan ASCII, UTF-16BE, and UTF-16LE decoded views of binary bytes."""
    hits: list[tuple[int, str]] = []
    hits.extend(
        scan_text_hashed(data.decode("latin-1"), manifest, split_camel_case=split_camel_case, memo=memo)
    )
    if len(data) >= 4:
        for encoding in ("utf-16-be", "utf-16-le"):
            for offset in (0, 1):
                chunk = data[offset : len(data) - ((len(data) - offset) % 2)]
                decoded = chunk.decode(encoding, errors="ignore")
                hits.extend(
                    scan_text_hashed(decoded, manifest, split_camel_case=split_camel_case, memo=memo)
                )
    return hits


def run_self_test(manifest: dict[str, Any] = HASH_MANIFEST) -> None:
    """Fail closed unless the manifest is valid and positive control detection fires."""
    validate_manifest(manifest)
    canary = "stanenecont"
    canary_hash = hashlib.sha256(canary.encode("ascii")).hexdigest()
    test_manifest = {
        "version": 1,
        "entries": [{"length": len(canary), "word_start": False, "sha256": canary_hash}],
        "tree_only_entries": [],
    }
    text_hits = scan_text_hashed(f"prefix {canary} suffix", test_manifest)
    if len(text_hits) != 1 or text_hits[0][1] != canary_hash:
        raise RuntimeError("self-test failed: text positive control did not fire")
    bin_hits = scan_binary_bytes(canary.encode("utf-16-be"), test_manifest)
    if not bin_hits:
        raise RuntimeError("self-test failed: binary UTF-16 positive control did not fire")
    clean_hits = scan_text_hashed("completely unrelated text", test_manifest)
    if clean_hits:
        raise RuntimeError("self-test failed: clean control produced a false hit")


def split_credit_blocks(text: str) -> tuple[str, list[str], list[str]]:
    """Extract credit blocks delimited by CREDIT_START..CREDIT_END."""
    errors: list[str] = []
    blocks: list[str] = []
    outside_parts: list[str] = []
    pos = 0
    while True:
        start = text.find(CREDIT_START, pos)
        if start == -1:
            tail = text[pos:]
            if CREDIT_END in tail:
                errors.append("unmatched credit end marker")
            outside_parts.append(tail)
            break
        prefix = text[pos:start]
        if CREDIT_END in prefix:
            errors.append("unmatched credit end marker before start marker")
        outside_parts.append(prefix)
        end = text.find(CREDIT_END, start + len(CREDIT_START))
        if end == -1:
            errors.append("unclosed credit start marker")
            outside_parts.append(text[start:])
            break
        block = text[start + len(CREDIT_START) : end]
        if CREDIT_START in block:
            errors.append("nested credit start marker")
        blocks.append(block)
        pos = end + len(CREDIT_END)
    return "".join(outside_parts), blocks, errors


def check_readme_credit(readme_text: str, manifest: dict[str, Any] = HASH_MANIFEST) -> tuple[list[str], int]:
    errors: list[str] = []
    outside, blocks, parse_errors = split_credit_blocks(readme_text)
    errors.extend(parse_errors)
    if len(blocks) != 1:
        errors.append(f"README.md must contain exactly 1 credit marker pair, found {len(blocks)}")
        return errors, 0

    block = blocks[0]
    if "Copyright" not in block:
        errors.append("README.md credit block is missing copyright lines")
    if block.count("Copyright") < 2:
        errors.append("README.md credit block must carry both upstream and fork copyright lines")
    if "2026-" not in block:
        errors.append("README.md credit block is missing a dated modification notice")

    outside_hits = scan_text_hashed(outside, manifest)
    if outside_hits:
        errors.append(f"README.md has {len(outside_hits)} gate match(es) outside the credit block")

    allowlisted = len(scan_text_hashed(block, manifest))
    if allowlisted != EXPECTED_CREDIT_ALLOWLIST_COUNT:
        errors.append(
            f"README.md credit block allowlisted count is {allowlisted}, expected {EXPECTED_CREDIT_ALLOWLIST_COUNT}"
        )
    return errors, allowlisted


def check_gpl_and_brand(root: pathlib.Path) -> list[str]:
    errors: list[str] = []
    license_path = root / "LICENSE"
    if not license_path.is_file():
        errors.append("missing LICENSE")
    else:
        digest = hashlib.sha256(license_path.read_bytes()).hexdigest()
        if digest != EXPECTED_LICENSE_SHA256:
            errors.append(f"LICENSE SHA-256 mismatch: {digest} != {EXPECTED_LICENSE_SHA256}")

    brand_path = root / "app/src/brand.rs"
    if not brand_path.is_file():
        errors.append("missing app/src/brand.rs")
    else:
        brand_text = brand_path.read_text(encoding="utf-8")
        expected_line = f'pub const SOURCE_URL: Option<&str> = Some("{EXPECTED_SOURCE_URL}");'
        if expected_line not in brand_text:
            errors.append(f"app/src/brand.rs SOURCE_URL does not equal {EXPECTED_SOURCE_URL}")

    notices_path = root / "xtask/src/notices.rs"
    agent_notice = root / "licenses/agent-browser/NOTICE"
    if not notices_path.is_file() or "agent-browser" not in notices_path.read_text(encoding="utf-8"):
        errors.append("xtask/src/notices.rs does not include agent-browser notice")
    if not agent_notice.is_file() or "Apache License, Version 2.0" not in agent_notice.read_text(encoding="utf-8"):
        errors.append("licenses/agent-browser/NOTICE is missing or lacks Apache-2.0 text")
    return errors


def check_workflows_security(root: pathlib.Path) -> list[str]:
    errors: list[str] = []
    wf_root = root / ".github"
    if not wf_root.is_dir():
        return errors

    for path in sorted(wf_root.rglob("*.yml")) + sorted(wf_root.rglob("*.yaml")):
        rel = path.relative_to(root).as_posix()
        text = path.read_text(encoding="utf-8")
        lines = text.splitlines()
        for lineno, line in enumerate(lines, start=1):
            match = USES_RE.match(line)
            if not match:
                continue
            ref = match.group(1)
            comment = (match.group(2) or "").strip()
            if ref.startswith("./"):
                continue
            if not HEX40_USES_RE.match(ref):
                errors.append(f"{rel}:{lineno}: action not pinned by 40-char SHA: {ref}")
            if not comment.startswith("# "):
                errors.append(f"{rel}:{lineno}: pinned action missing version comment: {ref}")

        if "create-github-app-token" in text and APP_WORKFLOWS_WRITE_RE.search(text):
            errors.append(f"{rel}: fork workflow requests permission-workflows: write (violates APP-1)")
        if WORKFLOWS_WRITE_RE.search(text):
            errors.append(f"{rel}: workflow requests workflows: write (violates APP-1)")
        if SECRETS_REF_RE.search(text):
            errors.append(f"{rel}: public workflow references repo secrets (violates zero-secrets rule)")

    pr_assets = root / ".github/pr-assets"
    if pr_assets.exists() and any(pr_assets.rglob("*")):
        errors.append(".github/pr-assets must not contain committed PR assets")
    return errors


def scan_tree(
    root: pathlib.Path,
    manifest: dict[str, Any] = HASH_MANIFEST,
    *,
    enforce_fork_invariants: bool = True,
) -> tuple[list[str], int]:
    """Scan working tree files, paths, symlinks, and binaries."""
    run_self_test(manifest)
    errors: list[str] = []
    memo: dict[str, str] = {}
    allowlisted = 0

    for dirpath, dirnames, filenames in os.walk(root):
        rel_dir = pathlib.Path(dirpath).relative_to(root)
        next_dirs: list[str] = []
        for d in sorted(dirnames):
            if d in SKIP_DIRS:
                continue
            d_full = pathlib.Path(dirpath) / d
            d_rel = (rel_dir / d).as_posix() if rel_dir != pathlib.Path(".") else d
            if scan_text_hashed(d_rel, manifest, memo=memo):
                errors.append(f"path leak: {d_rel}")
            if d_full.is_symlink():
                target = os.readlink(d_full)
                if scan_text_hashed(target, manifest, memo=memo):
                    errors.append(f"symlink leak: {d_rel} -> {target}")
                continue
            next_dirs.append(d)
        dirnames[:] = next_dirs
        for name in sorted(filenames):
            full = pathlib.Path(dirpath) / name
            rel = (rel_dir / name).as_posix() if rel_dir != pathlib.Path(".") else name

            if scan_text_hashed(rel, manifest, memo=memo):
                errors.append(f"path leak: {rel}")

            if full.is_symlink():
                target = os.readlink(full)
                if scan_text_hashed(target, manifest, memo=memo):
                    errors.append(f"symlink leak: {rel} -> {target}")
                continue

            raw = full.read_bytes()
            if b"\x00" in raw:
                hits = scan_binary_bytes(raw, manifest, memo=memo)
                if hits:
                    errors.append(f"binary leak: {rel} ({len(hits)} match(es))")
                continue

            text = raw.decode("utf-8", errors="replace")
            if rel == "README.md" and enforce_fork_invariants:
                readme_errors, allowlisted = check_readme_credit(text, manifest)
                errors.extend(readme_errors)
                continue

            if CREDIT_START in text or CREDIT_END in text:
                errors.append(f"credit marker forbidden outside README.md: {rel}")

            hits = scan_text_hashed(text, manifest, memo=memo)
            if hits:
                errors.append(f"text leak: {rel} ({len(hits)} match(es))")

    if enforce_fork_invariants:
        if not (root / "README.md").is_file():
            errors.append("missing README.md")
        errors.extend(check_gpl_and_brand(root))
        errors.extend(check_workflows_security(root))

    return errors, allowlisted


def scan_mirror_repo(repo_dir: pathlib.Path, manifest: dict[str, Any] = HASH_MANIFEST) -> list[str]:
    """Scan every ref, commit message, identity, path, and blob in a git mirror clone."""
    run_self_test(manifest)
    errors: list[str] = []
    memo: dict[str, str] = {}

    commits = subprocess.run(
        ["git", "-C", str(repo_dir), "rev-list", "--all"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.splitlines()

    seen_blobs: set[tuple[str, str]] = set()
    for sha in commits:
        meta = subprocess.run(
            ["git", "-C", str(repo_dir), "show", "-s", "--format=%an%x00%ae%x00%cn%x00%ce%x00%B", sha],
            check=True,
            capture_output=True,
            text=True,
        ).stdout
        parts = meta.split("\x00", 4)
        if len(parts) == 5:
            an, ae, cn, ce, body = parts
            for label, val in (("author_name", an), ("author_email", ae), ("committer_name", cn), ("committer_email", ce)):
                if scan_text_hashed(val, manifest, include_tree_only=False, memo=memo):
                    errors.append(f"commit {sha[:7]} {label} leak")
            if scan_text_hashed(body, manifest, include_tree_only=True, memo=memo):
                errors.append(f"commit {sha[:7]} message leak")

        tree_raw = subprocess.run(
            ["git", "-C", str(repo_dir), "ls-tree", "-r", "-z", sha],
            check=True,
            capture_output=True,
            text=True,
        ).stdout
        for line in tree_raw.split("\x00"):
            if not line:
                continue
            header, _, rel = line.partition("\t")
            _, obj_type, blob_sha = header.split()
            if obj_type != "blob":
                continue
            if scan_text_hashed(rel, manifest, memo=memo):
                errors.append(f"commit {sha[:7]} path leak: {rel}")
            key = (rel, blob_sha)
            if key in seen_blobs:
                continue
            seen_blobs.add(key)
            raw = subprocess.run(
                ["git", "-C", str(repo_dir), "cat-file", "blob", blob_sha],
                check=True,
                capture_output=True,
            ).stdout
            if b"\x00" in raw:
                if scan_binary_bytes(raw, manifest, memo=memo):
                    errors.append(f"commit {sha[:7]} binary leak: {rel}")
                continue
            text = raw.decode("utf-8", errors="replace")
            if rel == "README.md":
                outside, blocks, parse_errs = split_credit_blocks(text)
                if parse_errs or len(blocks) != 1:
                    errors.append(f"commit {sha[:7]} README.md invalid credit block")
                if scan_text_hashed(outside, manifest, memo=memo):
                    errors.append(f"commit {sha[:7]} README.md leak outside credit block")
            else:
                if CREDIT_START in text or CREDIT_END in text:
                    errors.append(f"commit {sha[:7]} forbidden credit marker in {rel}")
                if scan_text_hashed(text, manifest, memo=memo):
                    errors.append(f"commit {sha[:7]} text leak: {rel}")
    return errors


def scan_github_metadata(repo_slug: str, manifest: dict[str, Any] = HASH_MANIFEST) -> list[str]:
    """Scan all GitHub issues, PRs, comments, and releases via gh api."""
    run_self_test(manifest)
    errors: list[str] = []
    memo: dict[str, str] = {}
    endpoints = [
        ("issues", f"repos/{repo_slug}/issues?state=all&per_page=100"),
        ("issue-comments", f"repos/{repo_slug}/issues/comments?per_page=100"),
        ("pr-review-comments", f"repos/{repo_slug}/pulls/comments?per_page=100"),
        ("releases", f"repos/{repo_slug}/releases?per_page=100"),
    ]
    for label, endpoint in endpoints:
        raw = subprocess.run(
            ["gh", "api", "--paginate", "--slurp", endpoint],
            check=True,
            capture_output=True,
            text=True,
        ).stdout
        if not raw.strip():
            continue
        pages = json.loads(raw)
        items = [item for page in pages if isinstance(page, list) for item in page]
        for item in items:
            ref_id = item.get("number") or item.get("id") or "?"
            for field in ("title", "body", "name", "tag_name"):
                val = item.get(field)
                if isinstance(val, str) and scan_text_hashed(val, manifest, memo=memo):
                    errors.append(f"github {label} #{ref_id} {field} leak")
    return errors


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", type=pathlib.Path, default=None, help="Scan a working tree")
    parser.add_argument("--raw-tree", action="store_true", help="Skip fork GPL/credit invariants (for control scans)")
    parser.add_argument("--scan-mirror", type=pathlib.Path, default=None, help="Scan a bare git mirror clone")
    parser.add_argument("--scan-github", default=None, help="Scan issues, PRs, and releases for owner/repo")
    parser.add_argument("--manifest", type=pathlib.Path, default=None, help="Optional JSON manifest override")
    args = parser.parse_args(argv)

    manifest = HASH_MANIFEST
    if args.manifest is not None:
        manifest = json.loads(args.manifest.read_text(encoding="utf-8"))

    try:
        run_self_test(manifest)
    except (ValueError, RuntimeError) as exc:
        print(f"name-gate: {exc}", file=sys.stderr)
        return 1

    all_errors: list[str] = []
    allowlisted = 0
    if args.check is not None:
        errs, allowlisted = scan_tree(args.check, manifest, enforce_fork_invariants=not args.raw_tree)
        all_errors.extend(errs)
    if args.scan_mirror is not None:
        all_errors.extend(scan_mirror_repo(args.scan_mirror, manifest))
    if args.scan_github is not None:
        all_errors.extend(scan_github_metadata(args.scan_github, manifest))
    if args.check is None and args.scan_mirror is None and args.scan_github is None:
        errs, allowlisted = scan_tree(ROOT, manifest, enforce_fork_invariants=True)
        all_errors.extend(errs)

    if all_errors:
        for err in all_errors:
            print(f"name-gate: {err}", file=sys.stderr)
        print(f"name-gate: FAILED ({len(all_errors)} issue(s))", file=sys.stderr)
        return 1
    print(f"name-gate: OK (residual=0, allowlisted={allowlisted})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
