import json
import pathlib
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import cef_bump
import zed_bump


def _git(cwd: pathlib.Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


def _commit(repo: pathlib.Path, rel: str, content: str, msg: str) -> str:
    path = repo / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    _git(repo, "add", rel)
    _git(
        repo,
        "-c",
        "user.name=Test",
        "-c",
        "user.email=test@example.com",
        "commit",
        "-q",
        "-m",
        msg,
    )
    return _git(repo, "rev-parse", "HEAD")


class ZedBumpTests(unittest.TestCase):
    def _make_fixture(self, tmp: pathlib.Path) -> tuple[pathlib.Path, pathlib.Path, str, str]:
        zed = tmp / "zed"
        zed.mkdir()
        _git(zed, "init", "-q", "-b", "main")
        base_sha = _commit(zed, "crates/gpui_macos/src/window.rs", "fn open() {\n    let a = 1;\n    let b = 2;\n}\n", "base")
        clean_sha = _commit(zed, "README.md", "new release\n", "unrelated release change")
        conflict_sha = _commit(zed, "crates/gpui_macos/src/window.rs", "fn open() {\n    let replaced = 99;\n}\n", "rewrite window")

        root = tmp / "fork"
        (root / "patches").mkdir(parents=True)
        (root / "pins.json").write_text(json.dumps({"zed_rev": base_sha}), encoding="utf-8")
        patch = (
            "diff --git a/crates/gpui_macos/src/window.rs b/crates/gpui_macos/src/window.rs\n"
            "--- a/crates/gpui_macos/src/window.rs\n"
            "+++ a/crates/gpui_macos/src/window.rs\n"
            "@@ -1,4 +1,5 @@\n"
            " fn open() {\n"
            "     let a = 1;\n"
            "+    let borderless = true;\n"
            "     let b = 2;\n"
            " }\n"
        )
        (root / "patches/gpui-bare-popups.patch").write_text(patch, encoding="utf-8")
        return root, zed, clean_sha, conflict_sha

    def test_clean_three_way_apply_opens_one_pr_and_updates_pin(self):
        with tempfile.TemporaryDirectory() as tmp:
            root, zed, clean_sha, _ = self._make_fixture(pathlib.Path(tmp))
            forge = cef_bump.DryRunForge()
            res = zed_bump.run_zed_bump(root, str(zed), clean_sha, forge)
            self.assertEqual(res.status, "pr-opened")
            self.assertEqual(len(forge.prs), 1)
            self.assertEqual(len(forge.issues), 0)
            self.assertEqual(json.loads((root / "pins.json").read_text())["zed_rev"], clean_sha)

    def test_commit_and_push_writes_bot_zed_bump_branch(self):
        with tempfile.TemporaryDirectory() as tmp:
            t = pathlib.Path(tmp)
            root, zed, clean_sha, _ = self._make_fixture(t)
            bare = t / "origin.git"
            _git(t, "init", "-q", "--bare", "-b", "main", str(bare))
            _git(root, "init", "-q", "-b", "main")
            _git(root, "remote", "add", "origin", str(bare))
            _git(root, "add", ".")
            _git(root, "-c", "user.name=T", "-c", "user.email=t@e", "commit", "-q", "-m", "init")
            _git(root, "push", "-q", "-u", "origin", "main")

            forge = cef_bump.DryRunForge()
            res = zed_bump.run_zed_bump(root, str(zed), clean_sha, forge, commit_and_push=True)
            self.assertEqual(res.status, "pr-opened")
            pushed = _git(bare, "show", f"refs/heads/{zed_bump.BRANCH}:pins.json")
            self.assertEqual(json.loads(pushed)["zed_rev"], clean_sha)

    def test_conflicting_patch_opens_one_issue_and_zero_prs(self):
        with tempfile.TemporaryDirectory() as tmp:
            root, zed, _, conflict_sha = self._make_fixture(pathlib.Path(tmp))
            forge = cef_bump.DryRunForge()
            res = zed_bump.run_zed_bump(root, str(zed), conflict_sha, forge)
            self.assertEqual(res.status, "rejected")
            self.assertEqual(len(forge.prs), 0)
            self.assertEqual(len(forge.issues), 1)
            self.assertIn("gpui-bare-popups.patch", forge.issues[0]["body"])
            self.assertIn(zed_bump.ISSUE_MARKER, forge.issues[0]["body"])

    def test_rejects_invalid_target_rev_and_empty_patches(self):
        for bad in ("--upload-pack=evil", "deadbeef", "g" * 40):
            with self.assertRaises(ValueError):
                zed_bump.validate_target_rev(bad)
        self.assertEqual(zed_bump.main(["--target-rev=--evil", "--dry-run"]), 1)
        self.assertEqual(zed_bump.main(["--target-rev", "deadbeef", "--dry-run"]), 1)
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            (root / "patches").mkdir()
            (root / "pins.json").write_text(json.dumps({"zed_rev": "a" * 40}), encoding="utf-8")
            with self.assertRaises(RuntimeError):
                zed_bump.run_zed_bump(root, str(root), "b" * 40, cef_bump.DryRunForge())

    def test_refresh_lockfile_updates_and_commits_cargo_lock(self):
        with tempfile.TemporaryDirectory() as tmp:
            t = pathlib.Path(tmp)
            root, zed, clean_sha, _ = self._make_fixture(t)
            (root / "Cargo.lock").write_text('version = 4\n# old\n', encoding="utf-8")
            bare = t / "origin.git"
            _git(t, "init", "-q", "--bare", "-b", "main", str(bare))
            _git(root, "init", "-q", "-b", "main")
            _git(root, "remote", "add", "origin", str(bare))
            _git(root, "add", ".")
            _git(root, "-c", "user.name=T", "-c", "user.email=t@e", "commit", "-q", "-m", "init")
            _git(root, "push", "-q", "-u", "origin", "main")

            def fake_refresh(repo_root: pathlib.Path) -> None:
                (repo_root / "Cargo.lock").write_text('version = 4\n# refreshed\n', encoding="utf-8")

            forge = cef_bump.DryRunForge()
            with mock.patch.object(zed_bump, "refresh_workspace_lockfile", side_effect=fake_refresh) as refresh_mock:
                res = zed_bump.run_zed_bump(
                    root, str(zed), clean_sha, forge, commit_and_push=True, refresh_lockfile=True
                )
            refresh_mock.assert_called_once_with(root)
            self.assertEqual(res.status, "pr-opened")
            self.assertIn("# refreshed", _git(bare, "show", f"refs/heads/{zed_bump.BRANCH}:Cargo.lock"))

        calls: list[list[str]] = []

        def fake_run(cmd, **_kwargs):
            calls.append(list(cmd))
            return subprocess.CompletedProcess(cmd, 0)

        with mock.patch.object(subprocess, "run", side_effect=fake_run):
            zed_bump.refresh_workspace_lockfile(zed_bump.ROOT)
        self.assertEqual(calls[0][0], "bash")
        self.assertTrue(calls[0][1].endswith("scripts/vendor-gpui.sh"))
        self.assertEqual(calls[1], ["cargo", "update", "--workspace"])
        wf = (zed_bump.ROOT / ".github/workflows/zed-bump.yml").read_text(encoding="utf-8")
        self.assertIn("dtolnay/rust-toolchain", wf)

    def test_reloads_pins_after_fetching_refreshed_origin_main(self):
        with tempfile.TemporaryDirectory() as tmp:
            t = pathlib.Path(tmp)
            root, zed, clean_sha, _ = self._make_fixture(t)
            base_pins = json.loads((root / "pins.json").read_text(encoding="utf-8"))
            base_pins["cef_version"] = "158.0.6"
            (root / "pins.json").write_text(json.dumps(base_pins, indent=2) + "\n", encoding="utf-8")

            bare = t / "origin.git"
            _git(t, "init", "-q", "--bare", "-b", "main", str(bare))
            _git(root, "init", "-q", "-b", "main")
            _git(root, "remote", "add", "origin", str(bare))
            _git(root, "add", ".")
            _git(root, "-c", "user.name=T", "-c", "user.email=t@e", "commit", "-q", "-m", "init")
            _git(root, "push", "-q", "-u", "origin", "main")

            other = t / "other"
            _git(t, "clone", "-q", str(bare), str(other))
            newer_pins = {**base_pins, "cef_version": "158.0.8"}
            (other / "pins.json").write_text(json.dumps(newer_pins, indent=2) + "\n", encoding="utf-8")
            _git(other, "add", "pins.json")
            _git(other, "-c", "user.name=T", "-c", "user.email=t@e", "commit", "-q", "-m", "concurrent cef bump")
            _git(other, "push", "-q", "origin", "main")

            forge = cef_bump.DryRunForge()
            res = zed_bump.run_zed_bump(root, str(zed), clean_sha, forge, commit_and_push=True)
            self.assertEqual(res.status, "pr-opened")
            pushed = json.loads(_git(bare, "show", f"refs/heads/{zed_bump.BRANCH}:pins.json"))
            self.assertEqual(pushed["cef_version"], "158.0.8")
            self.assertEqual(pushed["zed_rev"], clean_sha)


if __name__ == "__main__":
    unittest.main()
