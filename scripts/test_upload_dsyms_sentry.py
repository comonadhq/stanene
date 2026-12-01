from __future__ import annotations

import json
import os
import pathlib
import stat
import subprocess
import sys
import tempfile
import unittest

SCRIPT = pathlib.Path(__file__).resolve().parent / "upload-dsyms-sentry.sh"
UUIDS = (
    "2E7B98CA-7D33-3544-BB52-E5CE297701CB",
    "BF30E060-E600-3E77-9637-A830DCB3E0A6",
    "C32C6A91-354B-3826-8756-8EE06DC0D33B",
)


def _write_stub_sentry_cli(bin_dir: pathlib.Path, capture_file: pathlib.Path) -> None:
    stub = bin_dir / "sentry-cli"
    stub.write_text(
        f"#!{sys.executable}\n"
        "import json, pathlib, sys\n"
        f"pathlib.Path({str(capture_file)!r}).write_text(json.dumps(sys.argv[1:]), encoding='utf-8')\n",
        encoding="utf-8",
    )
    stub.chmod(stub.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


def _write_release_dir(
    releases_dir: pathlib.Path,
    version: str = "0.1.7",
    *,
    with_dsyms: bool = True,
    with_uuids: bool = True,
) -> pathlib.Path:
    version_dir = releases_dir / version
    version_dir.mkdir(parents=True, exist_ok=True)
    if with_dsyms:
        dsyms_dir = version_dir / "dSYMs"
        for name in ("stanene-browser.dSYM", "stanene-browser_helper.dSYM", "stanene.dSYM"):
            (dsyms_dir / name / "Contents/Resources/DWARF").mkdir(parents=True, exist_ok=True)
    if with_uuids:
        lines = [
            f"{UUIDS[0]} arm64 dSYMs/stanene-browser.dSYM/Contents/Resources/DWARF/stanene_browser",
            f"{UUIDS[1]} arm64 dSYMs/stanene-browser_helper.dSYM/Contents/Resources/DWARF/stanene_browser_helper",
            f"{UUIDS[2]} arm64 dSYMs/stanene.dSYM/Contents/Resources/DWARF/stanene",
        ]
        (version_dir / "uuids.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return version_dir


def _run_script(
    version: str,
    bin_dir: pathlib.Path,
    releases_dir: pathlib.Path,
    extra_env: dict[str, str | None],
) -> subprocess.CompletedProcess[str]:
    env = {
        "PATH": f"{bin_dir}:{os.environ.get('PATH', '/usr/bin:/bin')}",
        "HOME": str(releases_dir),
        "STANENE_RELEASES_DIR": str(releases_dir),
    }
    for key, value in extra_env.items():
        if value is None:
            env.pop(key, None)
        else:
            env[key] = value
    return subprocess.run(
        ["bash", str(SCRIPT), version],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


class UploadDsymsSentryTests(unittest.TestCase):
    def test_uploads_dsyms_dir_with_eu_url_and_uuids_for_user_token(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            bin_dir = root / "bin"
            bin_dir.mkdir()
            capture = root / "argv.json"
            _write_stub_sentry_cli(bin_dir, capture)
            releases = root / "releases"
            version_dir = _write_release_dir(releases)

            proc = _run_script(
                "0.1.7",
                bin_dir,
                releases,
                {"SENTRY_AUTH_TOKEN": "sntryu_testtoken"},
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            argv = json.loads(capture.read_text(encoding="utf-8"))
            self.assertEqual(
                argv,
                [
                    "--url",
                    "https://de.sentry.io",
                    "debug-files",
                    "upload",
                    "--org",
                    "comonad",
                    "--project",
                    "stanene-browser",
                    "--id",
                    UUIDS[0],
                    "--id",
                    UUIDS[1],
                    "--id",
                    UUIDS[2],
                    "--require-all",
                    str(version_dir / "dSYMs"),
                ],
            )

    def test_omits_default_url_for_org_token_and_honors_explicit_sentry_url(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            bin_dir = root / "bin"
            bin_dir.mkdir()
            capture = root / "argv.json"
            _write_stub_sentry_cli(bin_dir, capture)
            releases = root / "releases"
            version_dir = _write_release_dir(releases)

            proc = _run_script(
                "0.1.7",
                bin_dir,
                releases,
                {"SENTRY_AUTH_TOKEN": "sntrys_fakeorgtoken"},
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            argv = json.loads(capture.read_text(encoding="utf-8"))
            self.assertNotIn("--url", argv)
            self.assertEqual(argv[:6], ["debug-files", "upload", "--org", "comonad", "--project", "stanene-browser"])
            self.assertEqual(argv[-2:], ["--require-all", str(version_dir / "dSYMs")])

            capture.unlink()
            proc_override = _run_script(
                "0.1.7",
                bin_dir,
                releases,
                {
                    "SENTRY_AUTH_TOKEN": "sntrys_fakeorgtoken",
                    "SENTRY_URL": "https://custom.sentry.example",
                },
            )
            self.assertEqual(proc_override.returncode, 0, proc_override.stderr)
            argv_override = json.loads(capture.read_text(encoding="utf-8"))
            self.assertEqual(argv_override[:3], ["--url", "https://custom.sentry.example", "debug-files"])

    def test_rejects_missing_auth_token(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            bin_dir = root / "bin"
            bin_dir.mkdir()
            capture = root / "argv.json"
            _write_stub_sentry_cli(bin_dir, capture)
            releases = root / "releases"
            _write_release_dir(releases)

            proc = _run_script("0.1.7", bin_dir, releases, {})
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn("SENTRY_AUTH_TOKEN", proc.stderr)
            self.assertFalse(capture.exists())

    def test_rejects_missing_or_empty_dsyms_dir(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            bin_dir = root / "bin"
            bin_dir.mkdir()
            capture = root / "argv.json"
            _write_stub_sentry_cli(bin_dir, capture)
            releases = root / "releases"
            version_dir = _write_release_dir(releases, with_dsyms=False)

            missing = _run_script("0.1.7", bin_dir, releases, {"SENTRY_AUTH_TOKEN": "sntryu_test"})
            self.assertNotEqual(missing.returncode, 0)
            self.assertFalse(capture.exists())

            (version_dir / "dSYMs").mkdir()
            (version_dir / "dSYMs/not-a-dsym.txt").write_text("x", encoding="utf-8")
            empty = _run_script("0.1.7", bin_dir, releases, {"SENTRY_AUTH_TOKEN": "sntryu_test"})
            self.assertNotEqual(empty.returncode, 0)
            self.assertFalse(capture.exists())

    def test_rejects_missing_or_empty_uuids_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            bin_dir = root / "bin"
            bin_dir.mkdir()
            capture = root / "argv.json"
            _write_stub_sentry_cli(bin_dir, capture)
            releases = root / "releases"
            version_dir = _write_release_dir(releases, with_uuids=False)

            missing = _run_script("0.1.7", bin_dir, releases, {"SENTRY_AUTH_TOKEN": "sntryu_test"})
            self.assertNotEqual(missing.returncode, 0)
            self.assertFalse(capture.exists())

            (version_dir / "uuids.txt").write_text("\n   \n", encoding="utf-8")
            empty = _run_script("0.1.7", bin_dir, releases, {"SENTRY_AUTH_TOKEN": "sntryu_test"})
            self.assertNotEqual(empty.returncode, 0)
            self.assertFalse(capture.exists())

            (version_dir / "uuids.txt").write_text("not-a-uuid arm64 dSYMs/x\n", encoding="utf-8")
            malformed = _run_script("0.1.7", bin_dir, releases, {"SENTRY_AUTH_TOKEN": "sntryu_test"})
            self.assertNotEqual(malformed.returncode, 0)
            self.assertFalse(capture.exists())

    def test_rejects_invalid_version_argument(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            bin_dir = root / "bin"
            bin_dir.mkdir()
            capture = root / "argv.json"
            _write_stub_sentry_cli(bin_dir, capture)
            releases = root / "releases"
            _write_release_dir(releases)

            proc = _run_script("../0.1.7", bin_dir, releases, {"SENTRY_AUTH_TOKEN": "sntryu_test"})
            self.assertEqual(proc.returncode, 2)
            self.assertFalse(capture.exists())


if __name__ == "__main__":
    unittest.main()
