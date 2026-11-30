import pathlib
import re
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import ci_changes


class CiChangesTests(unittest.TestCase):
    def test_docs_only_skips_macos_and_website(self):
        res = ci_changes.classify_paths(["README.md", "docs/adr/0004-the-browser-is-named-stanene.md"])
        self.assertEqual(res, {"run_macos": False, "run_website": False, "run_release_smoke": False})

    def test_website_only_runs_website_only(self):
        res = ci_changes.classify_paths(["website/src/pages/index.astro"])
        self.assertEqual(res, {"run_macos": False, "run_website": True, "run_release_smoke": False})

    def test_app_change_runs_macos_without_release_smoke(self):
        res = ci_changes.classify_paths(["app/src/main.rs"])
        self.assertEqual(res, {"run_macos": True, "run_website": False, "run_release_smoke": False})

    def test_xtask_or_lockfile_runs_release_smoke(self):
        for path in ("Cargo.lock", "pins.json", "scripts/bench_budget.py", "docs/benchmarks/budgets.json"):
            res = ci_changes.classify_paths([path])
            self.assertEqual(res, {"run_macos": True, "run_website": False, "run_release_smoke": True}, path)

    def test_unknown_path_and_workflow_changes_fail_open(self):
        for paths in (["mystery/file.txt"], [".github/workflows/ci.yml"], ["./.github/workflows/ci.yml"], [".docs/x"], [".README.md"], []):
            self.assertEqual(
                ci_changes.classify_paths(paths),
                {"run_macos": True, "run_website": True, "run_release_smoke": True},
                paths,
            )

    def test_gitignore_is_inert_after_dot_preservation(self):
        for path in (".gitignore", "./.gitignore"):
            self.assertEqual(
                ci_changes.classify_paths([path]),
                {"run_macos": False, "run_website": False, "run_release_smoke": False},
                path,
            )

    def test_ci_workflow_name_gate_has_no_path_filter(self):
        ci_yml = ci_changes.ROOT / ".github/workflows/ci.yml"
        self.assertTrue(ci_yml.is_file(), "ci.yml must exist")
        text = ci_yml.read_text(encoding="utf-8")
        on_section = text.split("\njobs:", 1)[0]
        self.assertNotRegex(on_section, r"^\s+paths(-ignore)?:", "ci.yml trigger must have no path filter")
        match = re.search(r"^  name-gate:\n((?:    .*\n|\n)+)", text, re.MULTILINE)
        self.assertIsNotNone(match, "ci.yml must define a name-gate job")
        job_block = match.group(1)
        self.assertNotRegex(job_block, r"^    if:", "name-gate job must have no conditional if:")


if __name__ == "__main__":
    unittest.main()
