import json
import pathlib
import subprocess
import sys
import tempfile
import unittest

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
            "+++ b/crates/gpui_macos/src/window.rs\n"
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

    def test_conflicting_patch_opens_one_issue_and_zero_prs(self):
        with tempfile.TemporaryDirectory() as tmp:
            root, zed, _, conflict_sha = self._make_fixture(pathlib.Path(tmp))
            forge = cef_bump.DryRunForge()
            res = zed_bump.run_zed_bump(root, str(zed), conflict_sha, forge)
            self.assertEqual(res.status, "rejected")
            self.assertEqual(len(forge.prs), 0)
            self.assertEqual(len(forge.issues), 1)
            self.assertIn("gpui-bare-popups.patch", forge.issues[0]["body"])


if __name__ == "__main__":
    unittest.main()
