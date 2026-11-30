import datetime
import json
import pathlib
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import cef_bump
import cef_watch

BASE_PINS = {
    "cef_crate": "158.0.0+158.0.6",
    "cef_version": "158.0.6",
    "cef_branch": "8127",
    "cef_commit": "23f1736e2d5e65155607a588e09ab3efd254dd38",
    "chromium_version": "158.0.8127.89",
    "zed_rev": "ef075910c99ce2c8fd07da4174e7c3bb71513f35",
}


def _git(cwd: pathlib.Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


class CefBumpClassificationTests(unittest.TestCase):
    def test_ignores_odd_chrome_159_and_flags_158_chrome_gap(self):
        ts = "2026-11-24T18:32:00Z"
        now = datetime.datetime(2026, 11, 29, 18, 0, tzinfo=datetime.UTC)
        actions = cef_bump.classify(
            BASE_PINS,
            index={"macosarm64": {"versions": []}},
            crate={"versions": [{"num": "158.0.0+158.0.6", "yanked": False}]},
            chrome_stable=[
                {"version": "159.0.8154.34", "time": ts},
                {"version": "158.0.8127.90", "time": ts},
            ],
            chrome_extended=[],
            now=now,
        )
        self.assertEqual(len(actions), 1)
        self.assertEqual(actions[0].kind, "chrome-gap")
        self.assertEqual(actions[0].level, "c")
        self.assertEqual(actions[0].details["chrome_version"], "158.0.8127.90")
        self.assertFalse(actions[0].details["escalate"])

    def test_chrome_gap_escalates_on_day_8_and_dedups_via_marker(self):
        ts = "2026-11-24T18:32:00Z"
        day_5 = datetime.datetime(2026, 11, 29, 19, 0, tzinfo=datetime.UTC)
        day_8 = datetime.datetime(2026, 12, 2, 19, 0, tzinfo=datetime.UTC)
        forge = cef_bump.DryRunForge()
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            (root / "pins.json").write_text(json.dumps(BASE_PINS), encoding="utf-8")
            a1 = cef_bump.classify(
                BASE_PINS,
                index={"macosarm64": {"versions": []}},
                crate={"versions": [{"num": "158.0.0+158.0.6", "yanked": False}]},
                chrome_stable=[],
                chrome_extended=[{"version": "158.0.8127.90", "time": ts}],
                now=day_5,
            )
            cef_bump.execute_actions(root, BASE_PINS, a1, forge, dry_run=True)
            a2 = cef_bump.classify(
                BASE_PINS,
                index={"macosarm64": {"versions": []}},
                crate={"versions": [{"num": "158.0.0+158.0.6", "yanked": False}]},
                chrome_stable=[],
                chrome_extended=[{"version": "158.0.8127.91", "time": ts}],
                now=day_8,
            )
            cef_bump.execute_actions(root, BASE_PINS, a2, forge, dry_run=True)
        self.assertEqual(len(forge.issues), 1)
        self.assertIn("security", forge.issues[0]["labels"])
        self.assertIn("cef-update", forge.issues[0]["labels"])
        self.assertEqual(forge.issues[0]["search_label"], "cef-update")
        self.assertIn("<!-- stanene-bot:chrome-gap:158 -->", forge.issues[0]["body"])

    def test_major_160_crate_opens_level_b_with_auto_merge_off(self):
        now = datetime.datetime(2026, 12, 10, 0, 0, tzinfo=datetime.UTC)
        actions = cef_bump.classify(
            BASE_PINS,
            index={
                "macosarm64": {
                    "versions": [
                        {
                            "channel": "stable",
                            "cef_version": "160.0.1+gabcdef1+chromium-160.0.8200.12",
                            "chromium_version": "160.0.8200.12",
                            "files": [{"last_modified": "2026-12-09T05:00:00Z"}],
                        }
                    ]
                }
            },
            crate={
                "versions": [
                    {"num": "160.0.0+160.0.1", "yanked": False},
                    {"num": "158.0.0+158.0.6", "yanked": False},
                ]
            },
            chrome_stable=[],
            chrome_extended=[],
            now=now,
        )
        major = [a for a in actions if a.kind == "major"]
        self.assertEqual(len(major), 1)
        self.assertEqual(major[0].level, "b")
        self.assertFalse(major[0].auto_merge)
        self.assertIn("needs-human-review", major[0].labels)

    def test_patch_crate_opens_level_a_pr_branch_and_updates_pins(self):
        now = datetime.datetime(2026, 12, 1, 0, 0, tzinfo=datetime.UTC)
        actions = cef_bump.classify(
            BASE_PINS,
            index={
                "macosarm64": {
                    "versions": [
                        {
                            "channel": "stable",
                            "cef_version": "158.0.8+g1112223+chromium-158.0.8127.95",
                            "chromium_version": "158.0.8127.95",
                            "files": [{"last_modified": "2026-11-30T05:00:00Z"}],
                        }
                    ]
                }
            },
            crate={
                "versions": [
                    {"num": "158.1.0+158.0.8", "yanked": False},
                    {"num": "158.0.0+158.0.6", "yanked": False},
                ]
            },
            chrome_stable=[],
            chrome_extended=[],
            now=now,
        )
        forge = cef_bump.DryRunForge()
        with tempfile.TemporaryDirectory() as tmp:
            t = pathlib.Path(tmp)
            bare = t / "origin.git"
            work = t / "work"
            _git(t, "init", "-q", "--bare", "-b", "main", str(bare))
            _git(t, "clone", "-q", str(bare), str(work))
            _git(work, "checkout", "-q", "-b", "main")
            (work / "pins.json").write_text(json.dumps(BASE_PINS, indent=2) + "\n", encoding="utf-8")
            _git(work, "add", "pins.json")
            _git(work, "-c", "user.name=T", "-c", "user.email=t@e", "commit", "-q", "-m", "init")
            _git(work, "push", "-q", "-u", "origin", "main")

            res = cef_bump.execute_actions(
                work,
                BASE_PINS,
                actions,
                forge,
                dry_run=False,
                commit_and_push=True,
                run_cargo_update=False,
                commit_map={"1112223": "c" * 40},
            )
            self.assertEqual(len(res), 1)
            self.assertEqual(res[0]["branch"], "bot/cef-patch")
            self.assertEqual(len(forge.prs), 1)
            self.assertTrue(forge.prs[0]["auto_merge"])
            pushed = _git(bare, "show", "refs/heads/bot/cef-patch:pins.json")
            self.assertEqual(json.loads(pushed)["cef_crate"], "158.1.0+158.0.8")
            self.assertEqual(json.loads(pushed)["cef_commit"], "c" * 40)

    def test_red_main_after_bot_or_sync_merge_opens_one_revert_pr(self):
        for msg in ("chore(cef): bump cef crate to 158.1.0+158.0.8", "Sync upstream 1234567"):
            forge = cef_bump.DryRunForge()
            num = cef_bump.check_main_revert(
                forge,
                [
                    {
                        "conclusion": "failure",
                        "headSha": "a" * 40,
                        "headBranch": "main",
                        "commitMessage": msg,
                        "url": "https://github.com/vahaah/stanene/actions/runs/1",
                    }
                ],
            )
            self.assertEqual(num, 1, msg)
            self.assertEqual(len(forge.reverts), 1)
            self.assertEqual(forge.reverts[0]["sha"], "a" * 40)

    def test_revert_commit_handles_both_regular_and_merge_commits(self):
        with tempfile.TemporaryDirectory() as tmp:
            t = pathlib.Path(tmp)
            bare = t / "origin.git"
            work = t / "work"
            _git(t, "init", "-q", "--bare", "-b", "main", str(bare))
            _git(t, "clone", "-q", str(bare), str(work))
            _git(work, "checkout", "-q", "-b", "main")
            (work / "a.txt").write_text("base\n", encoding="utf-8")
            _git(work, "add", "a.txt")
            _git(work, "-c", "user.name=T", "-c", "user.email=t@e", "commit", "-q", "-m", "base")

            _git(work, "checkout", "-q", "-b", "sync/upstream")
            (work / "a.txt").write_text("upstream\n", encoding="utf-8")
            _git(work, "add", "a.txt")
            _git(work, "-c", "user.name=T", "-c", "user.email=t@e", "commit", "-q", "-m", "upstream change")
            _git(work, "checkout", "-q", "main")
            _git(
                work,
                "-c",
                "user.name=T",
                "-c",
                "user.email=t@e",
                "merge",
                "--no-ff",
                "-m",
                "Sync upstream",
                "sync/upstream",
            )
            merge_sha = _git(work, "rev-parse", "HEAD")
            _git(work, "push", "-q", "-u", "origin", "main")

            branch = cef_bump.revert_commit_on_branch(work, merge_sha)
            self.assertEqual(branch, f"bot/revert-{merge_sha[:7]}")
            self.assertEqual((work / "a.txt").read_text(encoding="utf-8"), "base\n")

    def test_all_unreachable_feeds_exit_non_zero(self):
        with mock.patch.object(cef_watch, "fetch_json", return_value=None):
            self.assertEqual(cef_bump.main(["--dry-run"]), 1)

    def test_apply_pin_update_writes_single_source_and_cargo_major(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            (root / "pins.json").write_text(json.dumps(BASE_PINS), encoding="utf-8")
            (root / "Cargo.toml").write_text('[workspace.dependencies]\ncef = "158"\n', encoding="utf-8")
            updated = cef_bump.apply_pin_update(
                root,
                cef_crate="160.0.0+160.0.1",
                cef_version="160.0.1",
                cef_commit="b" * 40,
                chromium_version="160.0.8200.12",
                update_cargo_toml=True,
            )
            self.assertEqual(updated["cef_branch"], "8200")
            self.assertIn('cef = "160"', (root / "Cargo.toml").read_text(encoding="utf-8"))

    def test_replay_fixture_cli_dry_run_succeeds(self):
        fixture = cef_bump.ROOT / "scripts/testdata/cef_bump_replay_sample.json"
        self.assertEqual(cef_bump.main(["--replay", str(fixture), "--dry-run"]), 0)

    def test_update_cef_lockfile_invokes_precise_once_per_command(self):
        calls: list[list[str]] = []

        def fake_run(cmd, **_kwargs):
            calls.append(list(cmd))
            return subprocess.CompletedProcess(cmd, 0)

        with mock.patch.object(subprocess, "run", side_effect=fake_run):
            cef_bump.update_cef_lockfile(pathlib.Path("/tmp"), "158.1.0+158.0.8")

        self.assertEqual(
            calls,
            [
                ["cargo", "update", "-p", "cef", "--precise", "158.1.0+158.0.8"],
                ["cargo", "update", "-p", "cef-dll-sys", "--precise", "158.1.0+158.0.8"],
            ],
        )
        for cmd in calls:
            self.assertEqual(cmd.count("--precise"), 1)

    def test_cef_bump_workflow_vendors_gpui_before_running_updater(self):
        wf = (cef_bump.ROOT / ".github/workflows/cef-bump.yml").read_text(encoding="utf-8")
        vendor_pos = wf.find("scripts/vendor-gpui.sh")
        bump_pos = wf.find("scripts/cef_bump.py")
        self.assertGreater(vendor_pos, 0, "cef-bump.yml must bootstrap vendor/zed")
        self.assertLess(vendor_pos, bump_pos, "vendor-gpui.sh must run before cef_bump.py")

    def test_existing_major_branch_with_repair_commits_is_preserved(self):
        now = datetime.datetime(2026, 12, 10, 0, 0, tzinfo=datetime.UTC)
        actions = cef_bump.classify(
            BASE_PINS,
            index={
                "macosarm64": {
                    "versions": [
                        {
                            "channel": "stable",
                            "cef_version": "160.0.2+gabcdef2+chromium-160.0.8200.20",
                            "chromium_version": "160.0.8200.20",
                            "files": [{"last_modified": "2026-12-09T05:00:00Z"}],
                        }
                    ]
                }
            },
            crate={
                "versions": [
                    {"num": "160.0.1+160.0.2", "yanked": False},
                    {"num": "158.0.0+158.0.6", "yanked": False},
                ]
            },
            chrome_stable=[],
            chrome_extended=[],
            now=now,
        )
        forge = cef_bump.DryRunForge()
        with tempfile.TemporaryDirectory() as tmp:
            t = pathlib.Path(tmp)
            bare = t / "origin.git"
            work = t / "work"
            _git(t, "init", "-q", "--bare", "-b", "main", str(bare))
            _git(t, "clone", "-q", str(bare), str(work))
            _git(work, "checkout", "-q", "-b", "main")
            (work / "pins.json").write_text(json.dumps(BASE_PINS, indent=2) + "\n", encoding="utf-8")
            (work / "Cargo.toml").write_text('[workspace.dependencies]\ncef = "158"\n', encoding="utf-8")
            _git(work, "add", ".")
            _git(work, "-c", "user.name=T", "-c", "user.email=t@e", "commit", "-q", "-m", "init")
            _git(work, "push", "-q", "-u", "origin", "main")

            _git(work, "checkout", "-q", "-b", "bot/cef-major-160")
            (work / "pins.json").write_text(
                json.dumps({**BASE_PINS, "cef_crate": "160.0.0+160.0.1", "cef_version": "160.0.1"}) + "\n",
                encoding="utf-8",
            )
            _git(work, "add", "pins.json")
            _git(work, "-c", "user.name=T", "-c", "user.email=t@e", "commit", "-q", "-m", "initial bot major")
            (work / "repair.rs").write_text("// human or cef-fix repair\n", encoding="utf-8")
            _git(work, "add", "repair.rs")
            _git(work, "-c", "user.name=T", "-c", "user.email=t@e", "commit", "-q", "-m", "fix CEF 160 API")
            _git(work, "push", "-q", "-u", "origin", "bot/cef-major-160")
            _git(work, "checkout", "-q", "main")

            res = cef_bump.execute_actions(
                work,
                BASE_PINS,
                actions,
                forge,
                dry_run=False,
                commit_and_push=True,
                run_cargo_update=False,
                commit_map={"abcdef2": "d" * 40},
            )
            self.assertEqual(res, [{"kind": "major", "branch": "bot/cef-major-160", "status": "preserved"}])
            self.assertEqual(len(forge.prs), 0)
            self.assertEqual(
                _git(bare, "show", "refs/heads/bot/cef-major-160:repair.rs"),
                "// human or cef-fix repair",
            )

    def test_defers_pin_update_when_index_or_commit_resolution_fails(self):
        now = datetime.datetime(2026, 12, 1, 0, 0, tzinfo=datetime.UTC)
        actions_no_index = cef_bump.classify(
            BASE_PINS,
            index=None,
            crate={"versions": [{"num": "158.1.0+158.0.8", "yanked": False}]},
            chrome_stable=[],
            chrome_extended=[],
            now=now,
        )
        forge = cef_bump.DryRunForge()
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            original = json.dumps(BASE_PINS, indent=2) + "\n"
            (root / "pins.json").write_text(original, encoding="utf-8")
            with mock.patch.object(cef_bump, "resolve_full_cef_commit", return_value=None):
                res = cef_bump.execute_actions(
                    root,
                    BASE_PINS,
                    actions_no_index,
                    forge,
                    dry_run=False,
                    commit_and_push=False,
                    run_cargo_update=False,
                )
            self.assertEqual(res, [{"kind": "crate-patch", "branch": "bot/cef-patch", "status": "deferred-metadata"}])
            self.assertEqual(len(forge.prs), 0)
            self.assertEqual((root / "pins.json").read_text(encoding="utf-8"), original)

    def test_gh_forge_dispatches_ci_for_token_created_pr_and_workflows_grant_actions_write(self):
        gh_calls: list[list[str]] = []

        def fake_run(cmd, **_kwargs):
            gh_calls.append(list(cmd))
            if cmd[:3] == ["gh", "pr", "list"]:
                return subprocess.CompletedProcess(cmd, 0, stdout="[]", stderr="")
            if cmd[:3] == ["gh", "pr", "create"]:
                return subprocess.CompletedProcess(cmd, 0, stdout="https://github.com/vahaah/stanene/pull/7\n", stderr="")
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

        with mock.patch.object(subprocess, "run", side_effect=fake_run):
            num = cef_bump.GhForge().open_or_update_pr(
                branch="bot/cef-patch",
                title="chore(cef): bump",
                body="body",
                labels=("cef-update",),
                auto_merge=True,
            )
        self.assertEqual(num, 7)
        self.assertIn(["gh", "workflow", "run", "ci.yml", "--ref", "bot/cef-patch"], gh_calls)
        for rel in (".github/workflows/cef-bump.yml", ".github/workflows/zed-bump.yml"):
            text = (cef_bump.ROOT / rel).read_text(encoding="utf-8")
            self.assertIn("actions: write", text, rel)

    def test_skips_stale_cef_target_after_concurrent_base_upgrade(self):
        now = datetime.datetime(2026, 12, 1, 0, 0, tzinfo=datetime.UTC)
        actions = cef_bump.classify(
            BASE_PINS,
            index={
                "macosarm64": {
                    "versions": [
                        {
                            "channel": "stable",
                            "cef_version": "158.0.8+g1112223+chromium-158.0.8127.95",
                            "chromium_version": "158.0.8127.95",
                            "files": [{"last_modified": "2026-11-30T05:00:00Z"}],
                        }
                    ]
                }
            },
            crate={
                "versions": [
                    {"num": "158.1.0+158.0.8", "yanked": False},
                    {"num": "158.0.0+158.0.6", "yanked": False},
                ]
            },
            chrome_stable=[],
            chrome_extended=[],
            now=now,
        )
        forge = cef_bump.DryRunForge()
        with tempfile.TemporaryDirectory() as tmp:
            t = pathlib.Path(tmp)
            bare = t / "origin.git"
            work = t / "work"
            other = t / "other"
            _git(t, "init", "-q", "--bare", "-b", "main", str(bare))
            _git(t, "clone", "-q", str(bare), str(work))
            _git(work, "checkout", "-q", "-b", "main")
            (work / "pins.json").write_text(json.dumps(BASE_PINS, indent=2) + "\n", encoding="utf-8")
            _git(work, "add", "pins.json")
            _git(work, "-c", "user.name=T", "-c", "user.email=t@e", "commit", "-q", "-m", "init")
            _git(work, "push", "-q", "-u", "origin", "main")

            _git(t, "clone", "-q", str(bare), str(other))
            newer = {
                **BASE_PINS,
                "cef_crate": "158.2.0+158.0.9",
                "cef_version": "158.0.9",
                "cef_commit": "e" * 40,
                "chromium_version": "158.0.8127.99",
            }
            (other / "pins.json").write_text(json.dumps(newer, indent=2) + "\n", encoding="utf-8")
            _git(other, "add", "pins.json")
            _git(other, "-c", "user.name=T", "-c", "user.email=t@e", "commit", "-q", "-m", "newer cef")
            _git(other, "push", "-q", "origin", "main")

            res = cef_bump.execute_actions(
                work,
                BASE_PINS,
                actions,
                forge,
                dry_run=False,
                commit_and_push=True,
                run_cargo_update=False,
                commit_map={"1112223": "c" * 40},
            )
            self.assertEqual(res, [{"kind": "crate-patch", "branch": "bot/cef-patch", "status": "stale-target"}])
            self.assertEqual(len(forge.prs), 0)
            self.assertEqual(_git(bare, "for-each-ref", "refs/heads/bot/cef-patch"), "")


if __name__ == "__main__":
    unittest.main()
