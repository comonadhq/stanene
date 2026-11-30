#!/usr/bin/env python3
"""Verify that all CEF, Chromium, and Zed pins agree with pins.json."""

from __future__ import annotations

import argparse
import json
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
HEX40 = re.compile(r"^[0-9a-f]{40}$")
HARDCODED_PRODVERSION = re.compile(r"prodversion=\d+")
HARDCODED_SCRIPT_PIN = re.compile(r"^(CEF_VERSION|CEF_BRANCH|CEF_COMMIT|ZED_REV)=[0-9a-fA-F.]+$", re.MULTILINE)
HARDCODED_CI_CEF = re.compile(r"cef-macOS-[A-Za-z0-9_-]*-\d+\.\d+\.\d+")


def locked_package_versions(lock_text: str, package_name: str) -> list[str]:
    pattern = re.compile(rf'^name = "{re.escape(package_name)}"\nversion = "([^"]+)"$', re.MULTILINE)
    return pattern.findall(lock_text)


def cargo_toml_cef_req(toml_text: str) -> str | None:
    match = re.search(r'^cef\s*=\s*"([^"]+)"', toml_text, re.MULTILINE)
    return match.group(1) if match else None


def check_pins(root: pathlib.Path = ROOT) -> list[str]:
    errors: list[str] = []
    pins_path = root / "pins.json"
    if not pins_path.is_file():
        return ["missing pins.json"]

    try:
        pins = json.loads(pins_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        return [f"invalid pins.json: {exc}"]
    if not isinstance(pins, dict):
        return ["pins.json root must be a JSON object"]

    required = ("cef_crate", "cef_version", "cef_branch", "cef_commit", "chromium_version", "zed_rev")
    for field in required:
        val = pins.get(field)
        if not isinstance(val, str) or not val.strip():
            errors.append(f"pins.json missing string field: {field}")
    if errors:
        return errors

    cef_crate = pins["cef_crate"]
    cef_version = pins["cef_version"]
    cef_branch = pins["cef_branch"]
    cef_commit = pins["cef_commit"]
    chromium_version = pins["chromium_version"]
    zed_rev = pins["zed_rev"]

    crate_prefix, plus, crate_cef = cef_crate.partition("+")
    if not plus or crate_cef != cef_version:
        errors.append(f"pins.json cef_crate {cef_crate!r} does not bind cef_version {cef_version!r}")

    if not HEX40.match(cef_commit):
        errors.append(f"pins.json cef_commit is not a 40-char hex SHA: {cef_commit!r}")
    if not HEX40.match(zed_rev):
        errors.append(f"pins.json zed_rev is not a 40-char hex SHA: {zed_rev!r}")

    chromium_parts = chromium_version.split(".")
    if len(chromium_parts) != 4 or chromium_parts[2] != cef_branch:
        errors.append(
            f"pins.json chromium_version {chromium_version!r} does not match cef_branch {cef_branch!r}"
        )
    if chromium_parts[0] != cef_version.split(".")[0]:
        errors.append(
            f"pins.json chromium_version {chromium_version!r} major differs from cef_version {cef_version!r}"
        )

    cargo_toml = root / "Cargo.toml"
    if cargo_toml.is_file():
        req = cargo_toml_cef_req(cargo_toml.read_text(encoding="utf-8"))
        crate_major = crate_prefix.split(".")[0]
        if req != crate_major:
            errors.append(f"Cargo.toml cef = {req!r}, expected {crate_major!r}")
    else:
        errors.append("missing Cargo.toml")

    cargo_lock = root / "Cargo.lock"
    if cargo_lock.is_file():
        lock_text = cargo_lock.read_text(encoding="utf-8")
        for pkg in ("cef", "cef-dll-sys"):
            versions = locked_package_versions(lock_text, pkg)
            if versions != [cef_crate]:
                errors.append(f"Cargo.lock {pkg} versions={versions}, expected [{cef_crate!r}]")
    else:
        errors.append("missing Cargo.lock")

    for rel in ("scripts/build-cef-codecs.sh", "scripts/vendor-gpui.sh"):
        script_path = root / rel
        if script_path.is_file():
            text = script_path.read_text(encoding="utf-8")
            if "pins.json" not in text:
                errors.append(f"{rel} does not read pins.json")
            if HARDCODED_SCRIPT_PIN.search(text):
                errors.append(f"{rel} still hardcodes an engine pin literal")

    app_src = root / "app/src"
    if app_src.is_dir():
        for path in sorted(app_src.rglob("*.rs")):
            text = path.read_text(encoding="utf-8")
            if HARDCODED_PRODVERSION.search(text):
                errors.append(f"{path.relative_to(root)} hardcodes prodversion= instead of engine_version()")

    ci_yml = root / ".github/workflows/ci.yml"
    if ci_yml.is_file():
        ci_text = ci_yml.read_text(encoding="utf-8")
        if HARDCODED_CI_CEF.search(ci_text):
            errors.append(".github/workflows/ci.yml hardcodes a literal CEF version in its cache key")

    return errors


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=pathlib.Path, default=ROOT)
    args = parser.parse_args(argv)
    errors = check_pins(args.root)
    if errors:
        for err in errors:
            print(f"pin-check: {err}", file=sys.stderr)
        return 1
    print("pin-check: OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
