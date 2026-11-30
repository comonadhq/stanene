import hashlib
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import name_gate


def _synthetic_manifest(word: str = "exampleword") -> dict:
    return {
        "version": 1,
        "entries": [
            {
                "length": len(word),
                "word_start": False,
                "sha256": hashlib.sha256(word.encode("ascii")).hexdigest(),
            }
        ],
        "tree_only_entries": [],
    }


class NameGateTests(unittest.TestCase):
    def test_empty_manifest_fails_closed(self):
        with self.assertRaises(ValueError):
            name_gate.run_self_test({"version": 1, "entries": [], "tree_only_entries": []})

    def test_credit_block_rules_allow_exactly_one_pair_in_readme_only(self):
        manifest = _synthetic_manifest("forbidden")
        valid_readme = (
            "# Stanene\n"
            f"{name_gate.CREDIT_START}\n"
            "Copyright (C) 2026 Upstream forbidden\n"
            "Copyright (C) 2026 Fork forbidden\n"
            "Modified 2026-11-30 forbidden\n"
            f"{name_gate.CREDIT_END}\n"
        )
        errs, count = name_gate.check_readme_credit(valid_readme, manifest)
        self.assertEqual(errs, [])
        self.assertEqual(count, 3)

        two_pairs = valid_readme + f"\n{name_gate.CREDIT_START}\nextra\n{name_gate.CREDIT_END}\n"
        errs2, _ = name_gate.check_readme_credit(two_pairs, manifest)
        self.assertTrue(any("exactly 1 credit marker pair" in e for e in errs2), errs2)

        leak_outside = valid_readme + "\nforbidden outside block\n"
        errs3, _ = name_gate.check_readme_credit(leak_outside, manifest)
        self.assertTrue(any("outside the credit block" in e for e in errs3), errs3)

    def test_credit_marker_in_other_file_fails(self):
        manifest = _synthetic_manifest("forbidden")
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            (root / "docs").mkdir()
            (root / "docs/x.md").write_text(
                f"{name_gate.CREDIT_START}\nforbidden\n{name_gate.CREDIT_END}\n",
                encoding="utf-8",
            )
            errs, _ = name_gate.scan_tree(root, manifest, enforce_fork_invariants=False)
            self.assertTrue(any("credit marker forbidden outside README.md" in e for e in errs), errs)

    def test_workflow_security_rejects_unpinned_action_and_workflows_write(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            wf = root / ".github/workflows"
            wf.mkdir(parents=True)
            (wf / "bad.yml").write_text(
                "jobs:\n  x:\n    steps:\n"
                "      - uses: actions/checkout@v4\n"
                "      - uses: actions/create-github-app-token@f418cff399f7aef4c2f0ad47e25ca7a6abbdd6fc # v3.4.0\n"
                "        with:\n"
                "          permission-workflows: write\n",
                encoding="utf-8",
            )
            errs = name_gate.check_workflows_security(root)
            self.assertTrue(any("not pinned by 40-char SHA" in e for e in errs), errs)
            self.assertTrue(any("violates APP-1" in e for e in errs), errs)

    def test_mirror_scan_catches_planted_branch_leak(self):
        manifest = _synthetic_manifest("forbidden")
        with tempfile.TemporaryDirectory() as tmp:
            t = pathlib.Path(tmp)
            work = t / "work"
            bare = t / "mirror.git"
            work.mkdir()
            subprocess.run(["git", "init", "-q", "-b", "main"], cwd=work, check=True)
            (work / "clean.txt").write_text("clean\n", encoding="utf-8")
            subprocess.run(["git", "add", "."], cwd=work, check=True)
            subprocess.run(
                ["git", "-c", "user.name=Dev", "-c", "user.email=d@example.com", "commit", "-q", "-m", "init"],
                cwd=work,
                check=True,
            )
            subprocess.run(["git", "checkout", "-q", "-b", "planted"], cwd=work, check=True)
            (work / "leak.txt").write_text("contains forbidden token\n", encoding="utf-8")
            subprocess.run(["git", "add", "."], cwd=work, check=True)
            subprocess.run(
                ["git", "-c", "user.name=Dev", "-c", "user.email=d@example.com", "commit", "-q", "-m", "plant"],
                cwd=work,
                check=True,
            )
            subprocess.run(["git", "clone", "-q", "--mirror", str(work), str(bare)], check=True)
            errs = name_gate.scan_mirror_repo(bare, manifest)
            self.assertTrue(any("leak.txt" in e for e in errs), errs)

    def test_real_repo_passes_name_gate(self):
        errs, allowlisted = name_gate.scan_tree(name_gate.ROOT)
        self.assertEqual(errs, [])
        self.assertEqual(allowlisted, name_gate.EXPECTED_CREDIT_ALLOWLIST_COUNT)

    def test_cli_fails_with_empty_manifest_override(self):
        with tempfile.TemporaryDirectory() as tmp:
            bad = pathlib.Path(tmp) / "empty.json"
            bad.write_text(json.dumps({"version": 1, "entries": [], "tree_only_entries": []}), encoding="utf-8")
            self.assertEqual(name_gate.main(["--manifest", str(bad)]), 1)

    def test_camel_split_avoids_rodata_concat_false_positives_and_catches_real_names(self):
        manifest = _synthetic_manifest("zqxvt")
        rodata = "TryFromIntErrzqxVtLength HuffmanErrzqxVtStream InvalidColzqxVtDepth"
        self.assertEqual(name_gate.scan_text_hashed(rodata, manifest, split_camel_case=True), [])
        for leaked in ("ZqxvtBrowser", "zqxvt_browser", "ZQXVT_DEV", "myzqxvtapp"):
            hits = name_gate.scan_text_hashed(leaked, manifest, split_camel_case=True)
            self.assertEqual(len(hits), 1, leaked)

    def test_workflow_security_catches_quoted_and_flow_workflows_write(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            wf = root / ".github/workflows"
            wf.mkdir(parents=True)
            (wf / "flow.yml").write_text(
                "permissions: { contents: read, workflows: 'write' }\n",
                encoding="utf-8",
            )
            (wf / "app.yml").write_text(
                "steps:\n"
                "  - uses: actions/create-github-app-token@f418cff399f7aef4c2f0ad47e25ca7a6abbdd6fc # v3.4.0\n"
                "    with:\n"
                '      permission-workflows: "write"\n',
                encoding="utf-8",
            )
            errs = name_gate.check_workflows_security(root)
            self.assertTrue(any("flow.yml" in e and "APP-1" in e for e in errs), errs)
            self.assertTrue(any("app.yml" in e and "APP-1" in e for e in errs), errs)

    def test_workflow_security_rejects_repo_secret_references(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            wf = root / ".github/workflows"
            wf.mkdir(parents=True)
            (wf / "secret.yml").write_text(
                "jobs:\n  x:\n    steps:\n      - run: echo hi\n        env:\n          KEY: ${{ secrets.MY_KEY }}\n",
                encoding="utf-8",
            )
            errs = name_gate.check_workflows_security(root)
            self.assertTrue(any("zero-secrets" in e for e in errs), errs)

    def test_scan_tree_catches_directory_symlink_leaks(self):
        manifest = _synthetic_manifest("forbidden")
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            real_dir = root / "real"
            real_dir.mkdir()
            os.symlink("real", root / "forbidden_dir")
            os.symlink("forbidden_target", root / "ok_link")
            errs, _ = name_gate.scan_tree(root, manifest, enforce_fork_invariants=False)
            self.assertTrue(any("path leak: forbidden_dir" in e for e in errs), errs)
            self.assertTrue(any("symlink leak: ok_link -> forbidden_target" in e for e in errs), errs)

    def test_scan_github_metadata_flattens_slurped_pages(self):
        manifest = _synthetic_manifest("forbidden")
        slurped = json.dumps([[{"number": 1, "title": "clean"}], [{"number": 2, "title": "has forbidden"}]])
        fake_proc = subprocess.CompletedProcess(["gh"], 0, stdout=slurped, stderr="")
        with mock.patch.object(subprocess, "run", return_value=fake_proc) as run_mock:
            errs = name_gate.scan_github_metadata("owner/repo", manifest)
        self.assertIn("--slurp", run_mock.call_args_list[0].args[0])
        self.assertTrue(any("#2 title leak" in e for e in errs), errs)


if __name__ == "__main__":
    unittest.main()
