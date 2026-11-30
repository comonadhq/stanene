import os
import pathlib
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import check_cef_patches

SAMPLE_PATCH = """\
diff --git a/chrome/browser/ui/passwords/manage_passwords_ui_controller.h b/chrome/browser/ui/passwords/manage_passwords_ui_controller.h
--- a/chrome/browser/ui/passwords/manage_passwords_ui_controller.h
+++ b/chrome/browser/ui/passwords/manage_passwords_ui_controller.h
@@ -1,5 +1,6 @@
 class ManagePasswordsUIController {
   void Init();
   void OnPasswordSubmitted();
+  void NotifyBridge();
   void End();
 };
"""


class CheckCefPatchesTests(unittest.TestCase):
    def test_unique_context_passes_on_matching_target(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            patches = root / "patches"
            patches.mkdir()
            (patches / "chromium-seam.patch").write_text(SAMPLE_PATCH, encoding="utf-8")
            target = root / "tree/chromium/chrome/browser/ui/passwords/manage_passwords_ui_controller.h"
            target.parent.mkdir(parents=True)
            target.write_text(
                "class ManagePasswordsUIController {\n"
                "  void Init();\n"
                "  void OnPasswordSubmitted();\n"
                "  void End();\n"
                "};\n",
                encoding="utf-8",
            )
            errors = check_cef_patches.verify_patches(
                patches, "0" * 40, "158.0.8127.89", local_tree=root / "tree"
            )
            self.assertEqual(errors, [])

    def test_mismatched_target_fails_like_156_vs_158_break(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            patches = root / "patches"
            patches.mkdir()
            (patches / "chromium-seam.patch").write_text(SAMPLE_PATCH, encoding="utf-8")
            target = root / "tree/chromium/chrome/browser/ui/passwords/manage_passwords_ui_controller.h"
            target.parent.mkdir(parents=True)
            target.write_text(
                "class ManagePasswordsUIController {\n"
                "  void LegacyInit();\n"
                "};\n",
                encoding="utf-8",
            )
            errors = check_cef_patches.verify_patches(
                patches, "0" * 40, "156.0.8078.100", local_tree=root / "tree"
            )
            self.assertTrue(any("git apply --check failed" in e for e in errors), errors)

    def test_ambiguous_duplicate_hunk_context_fails(self):
        source = (
            "class ManagePasswordsUIController {\n"
            "  void Init();\n"
            "  void OnPasswordSubmitted();\n"
            "  void End();\n"
            "};\n"
            "class ManagePasswordsUIController {\n"
            "  void Init();\n"
            "  void OnPasswordSubmitted();\n"
            "  void End();\n"
            "};\n"
        )
        errors = check_cef_patches.check_unique_contexts(
            SAMPLE_PATCH,
            {"chrome/browser/ui/passwords/manage_passwords_ui_controller.h": source},
        )
        self.assertTrue(any("ambiguous context matches 2" in e for e in errors), errors)

    def test_relative_patches_dir_applies_cleanly(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            patches = root / "patches"
            patches.mkdir()
            (patches / "chromium-seam.patch").write_text(SAMPLE_PATCH, encoding="utf-8")
            target = root / "tree/chromium/chrome/browser/ui/passwords/manage_passwords_ui_controller.h"
            target.parent.mkdir(parents=True)
            target.write_text(
                "class ManagePasswordsUIController {\n"
                "  void Init();\n"
                "  void OnPasswordSubmitted();\n"
                "  void End();\n"
                "};\n",
                encoding="utf-8",
            )
            prev = pathlib.Path.cwd()
            try:
                os.chdir(root)
                errors = check_cef_patches.verify_patches(
                    pathlib.Path("patches"), "0" * 40, "158.0.8127.89", local_tree=pathlib.Path("tree")
                )
            finally:
                os.chdir(prev)
            self.assertEqual(errors, [])

    def test_cache_dir_serves_pinned_files_without_network(self):
        source = (
            "class ManagePasswordsUIController {\n"
            "  void Init();\n"
            "  void OnPasswordSubmitted();\n"
            "  void End();\n"
            "};\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            patches = root / "patches"
            patches.mkdir()
            (patches / "chromium-seam.patch").write_text(SAMPLE_PATCH, encoding="utf-8")
            cache_dir = root / "cache"

            with mock.patch.object(
                check_cef_patches, "fetch_chromium_file", return_value=source
            ) as fetch_mock:
                errors = check_cef_patches.verify_patches(
                    patches, "0" * 40, "158.0.8127.89", cache_dir=cache_dir
                )
            self.assertEqual(errors, [])
            self.assertEqual(fetch_mock.call_count, 1)

            with mock.patch.object(
                check_cef_patches,
                "fetch_chromium_file",
                side_effect=AssertionError("unexpected network fetch"),
            ):
                errors = check_cef_patches.verify_patches(
                    patches, "0" * 40, "158.0.8127.89", cache_dir=cache_dir
                )
            self.assertEqual(errors, [])


if __name__ == "__main__":
    unittest.main()
