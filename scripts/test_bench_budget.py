#!/usr/bin/env python3
"""Unit tests for scripts/bench_budget.py."""

from __future__ import annotations

import plistlib
import sys
import tempfile
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import bench_budget


def _good_results() -> dict:
    return {
        "schema": 1,
        "machine": {
            "model": "VirtualMac2,1",
            "chip": "Apple M2 (Virtual)",
            "cpu_count": 3,
            "memory_gb": 7,
            "macos": "26.0",
            "load_avg": [1.1, 1.2, 1.0],
        },
        "config": {"ten_tab_count": 10},
        "requests_served": 61,
        "errors": [],
        "metrics": {
            "launch_window_s": bench_budget.summarize_metric([0.8, 0.9, 1.0, 1.1, 1.2]),
            "launch_first_page_s": bench_budget.summarize_metric([1.1, 1.2, 1.3, 1.4, 1.5]),
            "one_tab_mb": bench_budget.summarize_metric([220.0, 230.0, 235.0, 240.0, 250.0], decimals=1),
            "ten_tabs_mb": bench_budget.summarize_metric([480.0, 490.0, 500.0, 510.0, 520.0], decimals=1),
        },
        "runs": {
            "one_tab": [
                {"mb": 235.0, "processes": 5, "ready_pages": 1, "by_role_mb": {"browser": 90.0, "renderer": 145.0}}
                for _ in range(5)
            ],
            "ten_tabs": [
                {"mb": 500.0, "processes": 12, "ready_pages": 10, "by_role_mb": {"browser": 100.0, "renderer": 400.0}}
                for _ in range(5)
            ],
        },
    }


def _budgets(mode: str = "enforce") -> dict:
    return {
        "schema": 1,
        "mode": mode,
        "min_launches": 5,
        "min_weighings": 5,
        "limits": {
            "launch_window_s": 2.5,
            "launch_first_page_s": 4.0,
            "one_tab_mb": 400.0,
            "ten_tabs_mb": 900.0,
        },
    }


class TestBenchBudget(unittest.TestCase):
    def test_parse_footprint_groups_roles_and_skips_summary(self) -> None:
        sample = """
======================================================================
stanene-browser [101]: 64-bit    Footprint: 80.5 MB (16384 bytes per page)
======================================================================
stanene-browser Helper [102]: 64-bit    Footprint: 512 KB (16384 bytes per page)
======================================================================
stanene-browser Helper (Renderer) [103]: 64-bit    Footprint: 1.0 GB (16384 bytes per page)
======================================================================
stanene-browser Helper [104]: 64-bit    Footprint: 1048576 B (16384 bytes per page)
======================================================================
Summary Footprint: 1106 MB
======================================================================
"""
        pid_args = {
            101: "/app/Stanene Browser",
            102: "/app/stanene-browser Helper --type=gpu-process",
            103: "/app/stanene-browser Helper (Renderer) --type=renderer",
            104: "/app/stanene-browser Helper --type=utility --utility-sub-type=network",
        }
        parsed = bench_budget.parse_footprint(sample, pid_args=pid_args)
        self.assertEqual(parsed["processes"], 4)
        self.assertEqual(parsed["total_mb"], 1106.0)
        self.assertEqual(
            parsed["by_role_mb"],
            {"browser": 80.5, "gpu": 0.5, "renderer": 1024.0, "utility": 1.0},
        )

    def test_summarize_metric_reports_median_range_and_spread(self) -> None:
        stat = bench_budget.summarize_metric([1.5, 1.0, 2.0, 1.25, 1.75])
        self.assertEqual(stat["count"], 5)
        self.assertEqual(stat["median"], 1.5)
        self.assertEqual(stat["min"], 1.0)
        self.assertEqual(stat["max"], 2.0)
        self.assertEqual(stat["spread"], 1.0)
        self.assertEqual(stat["spread_pct"], 66.7)
        self.assertEqual(bench_budget.summarize_metric([])["median"], None)

    def test_local_server_serves_fixtures_and_tracks_ready_beacons(self) -> None:
        with bench_budget.LocalBenchServer() as server:
            url = server.url("/rest", "r1")
            with urllib.request.urlopen(url, timeout=5) as resp:
                self.assertEqual(resp.status, 200)
                body = resp.read().decode("utf-8")
                self.assertIn("sendBeacon('/ready?", body)
            bad_req = urllib.request.Request(
                f"http://127.0.0.1:{server.port}/ready?run=r1&page=rest&nodes=1",
                data=b"ok",
                method="POST",
            )
            with urllib.request.urlopen(bad_req, timeout=5) as resp:
                self.assertEqual(resp.status, 204)
            self.assertEqual(server.ready_count("r1"), 0)
            req = urllib.request.Request(
                f"http://127.0.0.1:{server.port}/ready?run=r1&page=rest&nodes=4",
                data=b"ok",
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=5) as resp:
                self.assertEqual(resp.status, 204)
            self.assertIsNotNone(server.wait_for_page("r1", "rest", timeout=1.0))
            self.assertEqual(server.ready_count("r1"), 1)
            self.assertEqual(server.requests_served, 1)
            with self.assertRaises(urllib.error.HTTPError) as ctx:
                urllib.request.urlopen(f"http://127.0.0.1:{server.port}/missing", timeout=5)
            self.assertEqual(ctx.exception.code, 404)

    def test_evaluate_budgets_passes_clean_run(self) -> None:
        passed, failures, summary = bench_budget.evaluate_budgets(_good_results(), _budgets())
        self.assertTrue(passed)
        self.assertEqual(failures, [])
        self.assertIn("| `launch_window_s` | 1.0 s |", summary)
        self.assertIn("10-tab memory by process role", summary)

    def test_evaluate_budgets_enforces_overrun_and_report_mode_allows_it(self) -> None:
        results = _good_results()
        results["metrics"]["ten_tabs_mb"] = bench_budget.summarize_metric(
            [950.0, 960.0, 970.0, 980.0, 990.0],
            decimals=1,
        )
        passed_enforced, failures, summary = bench_budget.evaluate_budgets(results, _budgets("enforce"))
        self.assertFalse(passed_enforced)
        self.assertTrue(any("ten_tabs_mb" in item for item in failures))
        self.assertIn("| OVER |", summary)

        passed_report, report_failures, _ = bench_budget.evaluate_budgets(results, _budgets("report"))
        self.assertTrue(passed_report)
        self.assertEqual(report_failures, failures)

    def test_evaluate_budgets_fails_closed_on_missing_work_proof_even_in_report_mode(self) -> None:
        results = _good_results()
        results["runs"]["ten_tabs"][0]["ready_pages"] = 7
        passed, failures, _ = bench_budget.evaluate_budgets(results, _budgets("report"))
        self.assertFalse(passed)
        self.assertTrue(any("ready_pages=7" in item for item in failures))

    def test_evaluate_budgets_rejects_physical_impossibility(self) -> None:
        results = _good_results()
        results["metrics"]["ten_tabs_mb"] = bench_budget.summarize_metric(
            [100.0, 105.0, 110.0, 115.0, 120.0],
            decimals=1,
        )
        passed, failures, _ = bench_budget.evaluate_budgets(results, _budgets("report"))
        self.assertFalse(passed)
        self.assertTrue(any("physical sanity failed" in item for item in failures))

    def test_evaluate_budgets_fails_closed_when_enforce_limit_is_missing(self) -> None:
        budgets = _budgets("enforce")
        del budgets["limits"]["ten_tabs_mb"]
        passed, failures, _ = bench_budget.evaluate_budgets(_good_results(), budgets)
        self.assertFalse(passed)
        self.assertTrue(any("missing limit in enforce mode" in item for item in failures))

    def test_validate_isolated_bundle_rejects_signed_build_marker_even_when_adhoc(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bundle = Path(tmp) / "Stanene Browser.app"
            contents = bundle / "Contents"
            contents.mkdir(parents=True)
            with mock.patch.object(bench_budget, "is_developer_id_signed", return_value=False):
                with self.assertRaisesRegex(RuntimeError, "StaneneSignedBuild"):
                    bench_budget.validate_isolated_bundle(bundle, {"StaneneSignedBuild": True})
                with self.assertRaisesRegex(RuntimeError, "StaneneSignedBuild"):
                    bench_budget.validate_isolated_bundle(bundle, {})
                bench_budget.validate_isolated_bundle(bundle, {"StaneneSignedBuild": False})
            with (
                mock.patch.object(bench_budget, "is_developer_id_signed", return_value=True),
                self.assertRaisesRegex(RuntimeError, "Developer ID"),
            ):
                bench_budget.validate_isolated_bundle(bundle, {"StaneneSignedBuild": False})
            plist_path = contents / "Info.plist"
            with plist_path.open("wb") as fh:
                plistlib.dump({"CFBundleExecutable": "Stanene Browser", "StaneneSignedBuild": True}, fh)
            with (
                mock.patch.object(bench_budget.sys, "platform", "darwin"),
                mock.patch.object(bench_budget, "is_developer_id_signed", return_value=False),
                self.assertRaisesRegex(RuntimeError, "StaneneSignedBuild"),
            ):
                bench_budget.measure_bundle(
                    bundle,
                    launches=1,
                    weighings=1,
                    settle_one=0.0,
                    settle_ten=0.0,
                    tab_timeout=1.0,
                )


if __name__ == "__main__":
    unittest.main()
