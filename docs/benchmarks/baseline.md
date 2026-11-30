# Launch and Memory Benchmark Baseline

This document records the calibrated baseline for `scripts/bench_budget.py` and `docs/benchmarks/budgets.json`.

## Method

- Harness: `scripts/bench_budget.py` (Python standard library only, offline localhost HTTP fixtures, zero internet calls).
- Bundle: ad-hoc release bundle built with `cargo run -p xtask --locked -- release` (`StaneneSignedBuild=false`, stock CEF 158).
- Isolation: every run creates a fresh temporary `HOME`, seeds `settings.json` (`onboarded: true`) and `session.json` (initial localhost URL), and deletes the temporary profile afterward.
- Runs: 1 discarded warm-up launch + 5 measured launches (`n = 5`), 5 independent 1-tab weighings (`settle = 6.0 s`), and 5 independent 10-tab weighings (`settle = 10.0 s`).
- Work proof: every fixture verifies its rendered `.card` DOM count (`4` on `/rest`, `24` on `/page/0..9`) after two `requestAnimationFrame` ticks and posts a `/ready` beacon. Each complete benchmark run serves 61 local HTTP requests with 0 errors.
- Memory measurement: macOS `footprint` over the browser process tree and launchd-responsible children, attributed by Chromium `--type=` command-line role (`browser`, `gpu`, `renderer`, `utility`).

## Hosted CI Calibration (`macos-26`, Two Runs on Identical Binary)

Two consecutive `macos-26` CI runs (`VirtualMac2,1`, `Apple M1 (Virtual)`, 3 CPUs, 7 GB RAM, macOS `26.7.2`) measured the exact same `v0.1.4` browser binary under different shared-VM CPU contention:

- Run 1 (`46443938587`, commit `77cf2c9`, `2026-11-30T15:19:50Z`): moderate load `[5.84, 12.36, 18.19]`, 61 served requests, 0 errors.
- Run 2 (`46449716651`, commit `289c7c2`, `2026-11-30T15:57:00Z`): contended host load `[13.37, 20.20, 25.24]` (all build and test steps also ran `1.3x` to `1.5x` slower), 61 served requests, 0 errors.

| Metric | Run 1 Median (Range) | Run 2 Median (Range) | Cross-Run Shift | Budget (`enforce`) | Role |
|---|---:|---:|---:|---:|---|
| `launch_window_s` | `0.318 s` (`0.296..0.477 s`) | `1.208 s` (`1.081..1.976 s`) | `3.8x` | `<= 3.0 s` | Stall guardrail |
| `launch_first_page_s` | `1.456 s` (`1.244..1.798 s`) | `4.169 s` (`2.880..5.132 s`) | `2.9x` | `<= 8.0 s` | Stall guardrail |
| `one_tab_mb` | `290.0 MB` (`289.0..300.0 MB`) | `308.0 MB` (`288.0..320.0 MB`) | `+6.2%` | `<= 370.0 MB` | Tight regression gate |
| `ten_tabs_mb` | `597.0 MB` (`595.0..599.0 MB`) | `601.0 MB` (`597.0..606.0 MB`) | `+0.7%` | `<= 750.0 MB` | Tight regression gate |

### Hosted Process-Role Breakdown (Limiter Analysis)

| Workload (Hosted Run 1 / Run 2) | Processes | `browser` | `gpu` | `renderer` | `utility` | Median Total |
|---|---:|---:|---:|---:|---:|---:|
| 1 tab (`/rest`) | 8 | `88.0 / 108.0 MB` | `45.0 / 45.0 MB` | `113.0 / 111.0 MB` | `44.0 / 44.0 MB` | `290.0 / 308.0 MB` |
| 10 tabs (`/page/0..9`) | 17 | `102.0 / 105.0 MB` | `69.0 / 69.0 MB` | `380.0 / 381.0 MB` | `46.0 / 46.0 MB` | `597.0 / 601.0 MB` |

Key findings from hosted `macos-26` calibration:

1. **Memory is rock-solid on hosted VMs**: `ten_tabs_mb` drifted by only `4.0 MB` (`0.7%`) across two separate VMs despite a `2x+` jump in CPU load (`renderer` stayed at `380.0` vs `381.0 MB`, `gpu` at `69.0` vs `69.0 MB`, `utility` at `46.0` vs `46.0 MB`). Renderer processes are the primary 10-tab limiter (`63.4%` of total footprint, `~29.7 MB` per extra tab).
2. **Wall-clock launch time varies `3x` to `4x` on shared 3-vCPU VMs**: when host CPU load rose from `5.84` to `13.37`, `launch_window_s` shifted from `0.318 s` to `1.208 s` and `launch_first_page_s` shifted from `1.456 s` to `4.169 s` on the identical binary. Hosted timing limits therefore act as startup-stall guardrails (`<= 3.0 s` window, `<= 8.0 s` first page) to catch hangs or severe regressions without flaking; tighter sub-second timing gates await dedicated hardware (the S4 self-hosted builder Mac).

## Local Developer Mac Reference (Not Used for CI Thresholds)

- Machine: `Mac17,7`, `Apple M5 Max`, 18 CPUs, 128 GB RAM, macOS `27.2.1`, load average `[9.41, 7.8, 7.4]`.
- Proof: 61 local HTTP requests served, 0 errors.

| Metric | Median | Range (`min..max`) | Spread | Median Roles |
|---|---:|---:|---:|---|
| `launch_window_s` | `0.239 s` | `0.206..0.303 s` | `40.4%` | - |
| `launch_first_page_s` | `0.396 s` | `0.384..0.508 s` | `31.3%` | - |
| `one_tab_mb` | `416.0 MB` | `413.0..424.0 MB` | `2.6%` | `browser=154.0 MB`, `gpu=100.0 MB`, `renderer=116.0 MB`, `utility=46.0 MB` |
| `ten_tabs_mb` | `840.0 MB` | `832.0..849.0 MB` | `2.0%` | `browser=175.0 MB`, `gpu=217.0 MB`, `renderer=400.0 MB`, `utility=48.0 MB` |

Local desktop footprint is higher than the hosted VM (`840 MB` vs `597..601 MB`) mainly because HiDPI Retina backing stores increase `gpu` (`217 MB` vs `69 MB`) and `browser` (`175 MB` vs `102..105 MB`) surface memory. Always compare like-for-like hardware.

## Budget Policy and Recalibration

- Memory budgets enforce roughly `20%` to `25%` headroom over the hosted `macos-26` baseline (`one_tab_mb <= 370.0 MB`, `ten_tabs_mb <= 750.0 MB`) because cross-run memory noise stays below `6.2%` (`0.7%` on 10 tabs).
- Hosted timing budgets enforce coarse stall guardrails (`launch_window_s <= 3.0 s`, `launch_first_page_s <= 8.0 s`) with `~2x` headroom above the contended-VM median (`1.208 s` / `4.169 s`).
- Do not raise a budget limit to silence a regression. First inspect the uploaded `smoke-out/bench.json` artifact, check `machine.load_avg`, and identify which process role (`browser`, `gpu`, `renderer`, `utility`) or launch phase regressed.
- Recalibrate `docs/benchmarks/budgets.json` and update this report only after an intentional engine or runner change (or after moving the benchmark to dedicated hardware) with recorded CI run IDs and verified cause.
