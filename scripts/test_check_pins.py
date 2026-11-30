import json
import pathlib
import sys
import tempfile
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import check_pins


def _write_valid_repo(root: pathlib.Path) -> None:
    (root / "pins.json").write_text(
        json.dumps(
            {
                "cef_crate": "158.0.0+158.0.6",
                "cef_version": "158.0.6",
                "cef_branch": "8127",
                "cef_commit": "23f1736e2d5e65155607a588e09ab3efd254dd38",
                "chromium_version": "158.0.8127.89",
                "zed_rev": "ef075910c99ce2c8fd07da4174e7c3bb71513f35",
            }
        ),
        encoding="utf-8",
    )
    (root / "Cargo.toml").write_text('[workspace.dependencies]\ncef = "158"\n', encoding="utf-8")
    (root / "Cargo.lock").write_text(
        '[[package]]\nname = "cef"\nversion = "158.0.0+158.0.6"\n\n'
        '[[package]]\nname = "cef-dll-sys"\nversion = "158.0.0+158.0.6"\n',
        encoding="utf-8",
    )
    (root / "scripts").mkdir(parents=True, exist_ok=True)
    (root / "scripts/build-cef-codecs.sh").write_text("# reads pins.json\n", encoding="utf-8")
    (root / "scripts/vendor-gpui.sh").write_text("# reads pins.json\n", encoding="utf-8")
    (root / "app/src").mkdir(parents=True, exist_ok=True)
    (root / "app/src/extensions.rs").write_text("fn ok() {}\n", encoding="utf-8")


class CheckPinsTests(unittest.TestCase):
    def test_real_repo_pins_agree(self):
        self.assertEqual(check_pins.check_pins(check_pins.ROOT), [])

    def test_cargo_lock_drift_fails_non_zero(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            _write_valid_repo(root)
            (root / "Cargo.lock").write_text(
                '[[package]]\nname = "cef"\nversion = "158.0.1+158.0.7"\n\n'
                '[[package]]\nname = "cef-dll-sys"\nversion = "158.0.0+158.0.6"\n',
                encoding="utf-8",
            )
            errors = check_pins.check_pins(root)
            self.assertTrue(any("Cargo.lock cef" in e for e in errors), errors)
            self.assertEqual(check_pins.main(["--root", str(root)]), 1)

    def test_hardcoded_prodversion_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            _write_valid_repo(root)
            (root / "app/src/extensions.rs").write_text(
                'const U: &str = "https://x?prodversion=158.0.0.0";\n',
                encoding="utf-8",
            )
            errors = check_pins.check_pins(root)
            self.assertTrue(any("prodversion=" in e for e in errors), errors)

    def test_hardcoded_ci_cache_key_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            _write_valid_repo(root)
            (root / ".github/workflows").mkdir(parents=True, exist_ok=True)
            (root / ".github/workflows/ci.yml").write_text(
                "cache-entry: cef-macOS-ARM64-158.0.6\n",
                encoding="utf-8",
            )
            errors = check_pins.check_pins(root)
            self.assertTrue(any("ci.yml" in e for e in errors), errors)

    def test_non_dict_pins_json_returns_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            (root / "pins.json").write_text("[]\n", encoding="utf-8")
            errors = check_pins.check_pins(root)
            self.assertTrue(any("JSON object" in e for e in errors), errors)


if __name__ == "__main__":
    unittest.main()
