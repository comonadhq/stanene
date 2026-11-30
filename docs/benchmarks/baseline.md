# Launch and Memory Benchmark Baseline

This document records the calibrated baseline for `scripts/bench_budget.py` and `docs/benchmarks/budgets.json`.

## Method

- Harness: `scripts/bench_budget.py` (Python standard library only, offline localhost HTTP fixtures, zero internet calls).
- Bundle: ad-hoc release bundle built with `cargo run -p xtask --locked -- release` (`StaneneSignedBuild=false`, stock CEF 158).
- Isolation: every run creates a fresh temporary `HOME`, seeds `settings.json` (`onboarded: true`) and `session.json` (initial localhost URL), and deletes the temporary profile afterward.
- Runs: 1 discarded warm-up launch + 5 measured launches (`n = 5`), 5 independent 1-tab weighings (`settle = 6.0 s`), and 5 independent 10-tab weighings (`settle = 10.0 s`).
- Work proof: every fixture verifies its rendered `.card` DOM count (`4` on `/rest`, `24` on `/page/0..9`) after two `requestAnimationFrame` ticks and posts a `/ready` beacon. Each complete benchmark run serves 61 local HTTP requests with 0 errors.
- Memory measurement: macOS `footprint` over the browser process tree and launchd-responsible children, attributed by Chromium `--type=` command-line role (`browser`, `gpu`, `renderer`, `utility`).

## Hosted CI Baseline (`macos-26`, Budget Calibration Target)

- Run: GitHub Actions `ci.yml` run `46443938587` on commit `77cf2c9` (`2026-11-30T15:19:50Z`).
- Machine: `VirtualMac2,1`, `Apple M1 (Virtual)`, 3 CPUs, 7 GB RAM, macOS `26.7.2`, load average `[5.84, 12.36, 18.19]`.
- Proof: 61 local HTTP requests served, 0 errors, `ready_pages=1` on all 5 one-tab runs, `ready_pages=10` on all 5 ten-tab runs.

| Metric | Median | Range (`min..max`) | Spread | Budget (`enforce`) | Headroom over Median |
|---|---:|---:|---:|---:|---:|
| `launch_window_s` | `0.318 s` | `0.296..0.477 s` | `57.0%` (`0.181 s`) | `<= 1.0 s` | `+214%` (`+0.682 s`) |
| `launch_first_page_s` | `1.456 s` | `1.244..1.798 s` | `38.0%` (`0.554 s`) | `<= 3.2 s` | `+120%` (`+1.744 s`) |
| `one_tab_mb` | `290.0 MB` | `289.0..300.0 MB` | `3.8%` (`11.0 MB`) | `<= 370.0 MB` | `+27.6%` (`+80.0 MB`) |
| `ten_tabs_mb` | `597.0 MB` | `595.0..599.0 MB` | `0.7%` (`4.0 MB`) | `<= 750.0 MB` | `+25.6%` (`+153.0 MB`) |

### Hosted Process-Role Breakdown (Limiter Analysis)

| Workload | Processes | `browser` | `gpu` | `renderer` | `utility` | Median Total |
|---|---:|---:|---:|---:|---:|---:|
| 1 tab (`/rest`) | 8 | `88.0 MB` | `45.0 MB` | `113.0 MB` | `44.0 MB` | `290.0 MB` |
| 10 tabs (`/page/0..9`) | 17 | `102.0 MB` | `69.0 MB` | `380.0 MB` | `46.0 MB` | `597.0 MB` |

Renderer processes are the primary 10-tab memory limiter on hosted `macos-26`: 10 tabs consume `380.0 MB` (`63.7%` of total footprint), adding `+267.0 MB` across 9 additional renderer processes (`~29.7 MB` per tab), while `browser` (`+14.0 MB`), `gpu` (`+24.0 MB`), and `utility` (`+2.0 MB`) stay nearly flat.

## Local Developer Mac Reference (Not Used for CI Thresholds)

- Machine: `Mac17,7`, `Apple M5 Max`, 18 CPUs, 128 GB RAM, macOS `27.2.1`, load average `[9.41, 7.8, 7.4]`.
- Proof: 61 local HTTP requests served, 0 errors.

| Metric | Median | Range (`min..max`) | Spread | Median 10-Tab Roles |
|---|---:|---:|---:|---|
| `launch_window_s` | `0.239 s` | `0.206..0.303 s` | `40.4%` | - |
| `launch_first_page_s` | `0.396 s` | `0.384..0.508 s` | `31.3%` | - |
| `one_tab_mb` | `416.0 MB` | `413.0..424.0 MB` | `2.6%` | `browser=154.0 MB`, `gpu=100.0 MB`, `renderer=116.0 MB`, `utility=46.0 MB` |
| `ten_tabs_mb` | `840.0 MB` | `832.0..849.0 MB` | `2.0%` | `browser=175.0 MB`, `gpu=217.0 MB`, `renderer=400.0 MB`, `utility=48.0 MB` |

Local desktop footprint is higher than the hosted VM (`840 MB` vs `597 MB`) mainly because HiDPI Retina backing stores increase `gpu` (`217 MB` vs `69 MB`) and `browser` (`175 MB` vs `102 MB`) surface memory. Always compare like-for-like hardware.

## Budget Formula and Recalibration

- Timing budgets use `median + max(50% headroom, 3 * observed_spread)` rounded up to clean tenths so shared-VM CPU scheduling jitter does not cause false positives while real startup stalls fail CI.
- Memory budgets use `median + max(25% headroom, 3 * observed_spread)` rounded up to clean 10 MB increments.
- Do not raise a budget limit to silence a regression. First inspect the uploaded `smoke-out/bench.json` artifact and identify which process role (`browser`, `gpu`, `renderer`, `utility`) or launch phase regressed.
- Recalibrate `docs/benchmarks/budgets.json` and update this table only after an intentional engine/runner change (such as a Chromium major bump or GitHub macOS runner image upgrade) with a recorded CI run ID and verified cause.
