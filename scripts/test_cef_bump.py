import datetime
import json
import pathlib
import sys
import tempfile
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import cef_bump

BASE_PINS = {
    "cef_crate": "158.0.0+158.0.6",
    "cef_version": "158.0.6",
    "cef_branch": "8127",
    "cef_commit": "23f1736e2d5e65155607a588e09ab3efd254dd38",
    "chromium_version": "158.0.8127.89",
    "zed_rev": "ef075910c99ce2c8fd07da4174e7c3bb71513f35",
}


class CefBumpClassificationTests(unittest.TestCase):
    def test_ignores_odd_chrome_159_and_flags_158_chrome_gap(self):
        # Saved 2026-11-24 sample: Chrome shipped 159.0.8154.34 and 158.0.8127.90 together.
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

    def test_chrome_gap_escalates_on_day_8_as_security_issue(self):
        ts = "2026-11-24T18:32:00Z"
        day_8 = datetime.datetime(2026, 12, 2, 19, 0, tzinfo=datetime.UTC)
        actions = cef_bump.classify(
            BASE_PINS,
            index={"macosarm64": {"versions": []}},
            crate={"versions": [{"num": "158.0.0+158.0.6", "yanked": False}]},
            chrome_stable=[],
            chrome_extended=[{"version": "158.0.8127.90", "time": ts}],
            now=day_8,
        )
        self.assertEqual(len(actions), 1)
        self.assertEqual(actions[0].kind, "chrome-gap")
        self.assertTrue(actions[0].details["escalate"])
        self.assertIn("security", actions[0].labels)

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

    def test_patch_crate_opens_level_a_with_auto_merge_on(self):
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
        patches = [a for a in actions if a.kind == "crate-patch"]
        self.assertEqual(len(patches), 1)
        self.assertEqual(patches[0].level, "a")
        self.assertTrue(patches[0].auto_merge)
        self.assertEqual(patches[0].details["cef_short_commit"], "1112223")

    def test_red_main_after_bot_merge_opens_one_revert_pr(self):
        forge = cef_bump.DryRunForge()
        num = cef_bump.check_main_revert(
            forge,
            [
                {
                    "conclusion": "failure",
                    "headSha": "a" * 40,
                    "headBranch": "bot/cef-patch",
                    "commitMessage": "chore(cef): bump cef crate to 158.1.0+158.0.8",
                    "url": "https://github.com/vahaah/stanene/actions/runs/1",
                }
            ],
        )
        self.assertEqual(num, 1)
        self.assertEqual(len(forge.reverts), 1)
        self.assertEqual(forge.reverts[0]["sha"], "a" * 40)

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


if __name__ == "__main__":
    unittest.main()
