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


def _write_stub_dwarfdump(bin_dir: pathlib.Path, uuids: tuple[str, ...]) -> None:
    stub = bin_dir / "dwarfdump"
    lines = "\n".join(f"UUID: {u} (arm64) /stub/{u}" for u in uuids)
    stub.write_text(
        f"#!{sys.executable}\n"
        f"print({lines!r})\n",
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


class UploadDsymsSentryTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        root = pathlib.Path(self._tmp.name)
        self.bin_dir = root / "bin"
        self.bin_dir.mkdir()
        self.capture = root / "argv.json"
        _write_stub_sentry_cli(self.bin_dir, self.capture)
        _write_stub_dwarfdump(self.bin_dir, UUIDS)
        self.releases = root / "releases"

    def _run(self, version: str, extra_env: dict[str, str]) -> subprocess.CompletedProcess[str]:
        env = {
            "PATH": f"{self.bin_dir}:{os.environ.get('PATH', '/usr/bin:/bin')}",
            "HOME": str(self.releases),
            "STANENE_RELEASES_DIR": str(self.releases),
            **extra_env,
        }
        return subprocess.run(
            ["bash", str(SCRIPT), version],
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )

    def test_uploads_dsyms_dir_with_eu_url_and_uuids_for_user_token(self):
        version_dir = _write_release_dir(self.releases)
        proc = self._run("0.1.7", {"SENTRY_AUTH_TOKEN": "sntryu_testtoken"})
        self.assertEqual(proc.returncode, 0, proc.stderr)
        argv = json.loads(self.capture.read_text(encoding="utf-8"))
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
                str(version_dir / "dSYMs"),
            ],
        )

    def test_omits_default_url_for_org_token_and_honors_explicit_sentry_url(self):
        version_dir = _write_release_dir(self.releases)
        proc = self._run("0.1.7", {"SENTRY_AUTH_TOKEN": "sntrys_fakeorgtoken"})
        self.assertEqual(proc.returncode, 0, proc.stderr)
        argv = json.loads(self.capture.read_text(encoding="utf-8"))
        self.assertNotIn("--url", argv)
        self.assertNotIn("--require-all", argv)
        self.assertEqual(
            argv[:6],
            ["debug-files", "upload", "--org", "comonad", "--project", "stanene-browser"],
        )
        self.assertEqual(argv[-1], str(version_dir / "dSYMs"))

        self.capture.unlink()
        proc_override = self._run(
            "0.1.7",
            {
                "SENTRY_AUTH_TOKEN": "sntrys_fakeorgtoken",
                "SENTRY_URL": "https://custom.sentry.example",
            },
        )
        self.assertEqual(proc_override.returncode, 0, proc_override.stderr)
        argv_override = json.loads(self.capture.read_text(encoding="utf-8"))
        self.assertEqual(argv_override[:3], ["--url", "https://custom.sentry.example", "debug-files"])

    def test_rejects_uuid_missing_from_dsym_bundles(self):
        _write_release_dir(self.releases)
        _write_stub_dwarfdump(self.bin_dir, UUIDS[:2])
        proc = self._run("0.1.7", {"SENTRY_AUTH_TOKEN": "sntryu_test"})
        self.assertEqual(proc.returncode, 1)
        self.assertIn(f"Missing dSYM for UUID '{UUIDS[2]}'", proc.stderr)
        self.assertFalse(self.capture.exists())

    def test_rejects_missing_auth_token(self):
        _write_release_dir(self.releases)
        proc = self._run("0.1.7", {})
        self.assertEqual(proc.returncode, 1)
        self.assertIn("SENTRY_AUTH_TOKEN", proc.stderr)
        self.assertFalse(self.capture.exists())

    def test_rejects_missing_or_empty_dsyms_dir(self):
        version_dir = _write_release_dir(self.releases, with_dsyms=False)
        missing = self._run("0.1.7", {"SENTRY_AUTH_TOKEN": "sntryu_test"})
        self.assertEqual(missing.returncode, 1)
        self.assertIn("No dSYMs folder", missing.stderr)
        self.assertFalse(self.capture.exists())

        (version_dir / "dSYMs").mkdir()
        (version_dir / "dSYMs/not-a-dsym.txt").write_text("x", encoding="utf-8")
        empty = self._run("0.1.7", {"SENTRY_AUTH_TOKEN": "sntryu_test"})
        self.assertEqual(empty.returncode, 1)
        self.assertIn("No .dSYM bundles", empty.stderr)
        self.assertFalse(self.capture.exists())

    def test_rejects_missing_or_empty_uuids_file(self):
        version_dir = _write_release_dir(self.releases, with_uuids=False)
        missing = self._run("0.1.7", {"SENTRY_AUTH_TOKEN": "sntryu_test"})
        self.assertEqual(missing.returncode, 1)
        self.assertIn("No uuids.txt", missing.stderr)
        self.assertFalse(self.capture.exists())

        (version_dir / "uuids.txt").write_text("\n   \n", encoding="utf-8")
        empty = self._run("0.1.7", {"SENTRY_AUTH_TOKEN": "sntryu_test"})
        self.assertEqual(empty.returncode, 1)
        self.assertIn("No debug UUIDs", empty.stderr)
        self.assertFalse(self.capture.exists())

        (version_dir / "uuids.txt").write_text("not-a-uuid arm64 dSYMs/x\n", encoding="utf-8")
        malformed = self._run("0.1.7", {"SENTRY_AUTH_TOKEN": "sntryu_test"})
        self.assertEqual(malformed.returncode, 1)
        self.assertIn("Invalid UUID", malformed.stderr)
        self.assertFalse(self.capture.exists())

    def test_rejects_invalid_version_argument(self):
        _write_release_dir(self.releases)
        proc = self._run("../0.1.7", {"SENTRY_AUTH_TOKEN": "sntryu_test"})
        self.assertEqual(proc.returncode, 2)
        self.assertIn("Invalid version", proc.stderr)
        self.assertFalse(self.capture.exists())


if __name__ == "__main__":
    unittest.main()
