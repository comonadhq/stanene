#!/usr/bin/env python3
"""Deterministic launch and memory benchmark and CI budget gate for Stanene."""

from __future__ import annotations

import argparse
import ctypes
import http.server
import json
import os
import platform
import plistlib
import re
import shutil
import signal
import socketserver
import statistics
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
from pathlib import Path
from typing import Any, Self

WINDOW_MIN_SIZE = (400.0, 300.0)
FOOTPRINT_RE = re.compile(
    r"^(.+?)\s+\[(\d+)\]:[^\n]*?Footprint:\s*([\d.]+)\s*(B|KB|MB|GB)",
    re.MULTILINE,
)
UNIT_MB = {"B": 1.0 / 1048576.0, "KB": 1.0 / 1024.0, "MB": 1.0, "GB": 1024.0}
DEFAULT_TEN_COUNT = 10
METRIC_KEYS = (
    "launch_window_s",
    "launch_first_page_s",
    "one_tab_mb",
    "ten_tabs_mb",
)


def classify_process_role(name: str, args: str = "") -> str:
    if "--type=renderer" in args:
        return "renderer"
    if "--type=gpu-process" in args:
        return "gpu"
    if "--type=utility" in args:
        return "utility"
    if "--type=" in args:
        return "helper"
    lower = name.lower()
    if "renderer" in lower:
        return "renderer"
    if "gpu" in lower:
        return "gpu"
    if "helper" in lower:
        return "helper"
    if "stanene" in lower:
        return "browser"
    return "other"


def parse_footprint(output: str, pid_args: dict[int, str] | None = None) -> dict[str, Any]:
    by_pid: dict[int, dict[str, Any]] = {}
    args_map = pid_args or {}
    for raw_name, raw_pid, raw_val, unit in FOOTPRINT_RE.findall(output):
        pid = int(raw_pid)
        name = raw_name.strip()
        mb = float(raw_val) * UNIT_MB[unit]
        by_pid[pid] = {
            "pid": pid,
            "name": name,
            "role": classify_process_role(name, args_map.get(pid, "")),
            "mb": round(mb, 2),
        }
    roles: dict[str, float] = {}
    for entry in by_pid.values():
        role = entry["role"]
        roles[role] = round(roles.get(role, 0.0) + entry["mb"], 2)
    total_mb = round(sum(entry["mb"] for entry in by_pid.values()), 1)
    return {
        "total_mb": total_mb,
        "processes": len(by_pid),
        "by_role_mb": dict(sorted(roles.items())),
        "entries": sorted(by_pid.values(), key=lambda item: item["mb"], reverse=True),
    }


def summarize_metric(samples: list[float], *, decimals: int = 3) -> dict[str, Any]:
    if not samples:
        return {
            "count": 0,
            "samples": [],
            "median": None,
            "min": None,
            "max": None,
            "spread": None,
            "spread_pct": None,
        }
    ordered = sorted(samples)
    med = float(statistics.median(ordered))
    lo = float(ordered[0])
    hi = float(ordered[-1])
    spread = hi - lo
    spread_pct = (spread / med * 100.0) if med > 0 else 0.0
    return {
        "count": len(samples),
        "samples": [round(val, decimals) for val in samples],
        "median": round(med, decimals),
        "min": round(lo, decimals),
        "max": round(hi, decimals),
        "spread": round(spread, decimals),
        "spread_pct": round(spread_pct, 1),
    }


def render_fixture_html(page_id: str, run_id: str, *, sections: int) -> bytes:
    cards = []
    for idx in range(sections):
        cards.append(
            f'<section class="card" data-idx="{idx}">'
            f"<h2>Section {page_id}-{idx}</h2>"
            f"<p>{'Stanene deterministic benchmark layout text. ' * 12}</p>"
            f'<svg width="160" height="36" viewBox="0 0 160 36">'
            f'<rect x="2" y="2" width="{30 + (idx * 17) % 120}" height="32" rx="6" fill="#2563eb"/>'
            f"</svg></section>"
        )
    body = "".join(cards)
    query = urllib.parse.urlencode({"run": run_id, "page": page_id})
    html = (
        "<!doctype html><html lang='en'><head><meta charset='utf-8'>"
        f"<title>Stanene Bench {page_id}</title>"
        "<style>"
        "body{font:15px/1.5 -apple-system,sans-serif;margin:24px;background:#f8fafc;color:#0f172a}"
        ".grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(260px,1fr));gap:16px}"
        ".card{background:#fff;border:1px solid #cbd5e1;border-radius:10px;padding:14px}"
        "</style></head><body>"
        f"<h1>Fixture {page_id}</h1><main class='grid'>{body}</main>"
        "<script>"
        "const nodes = document.querySelectorAll('.card').length;"
        "requestAnimationFrame(() => requestAnimationFrame(() => {"
        f"  navigator.sendBeacon('/ready?{query}&nodes=' + nodes, 'ok');"
        "}));"
        "</script></body></html>"
    )
    return html.encode("utf-8")


class _ThreadedHTTPServer(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True
    allow_reuse_address = True


class LocalBenchServer:
    """Local HTTP server serving deterministic pages and recording /ready beacons."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._cond = threading.Condition(self._lock)
        self._ready: dict[str, dict[str, float]] = {}
        self._requests_served = 0
        self._server = _ThreadedHTTPServer(("127.0.0.1", 0), self._make_handler())
        self.port = int(self._server.server_address[1])
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)

    def _make_handler(self) -> type[http.server.BaseHTTPRequestHandler]:
        owner = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: object) -> None:
                return

            def do_GET(self) -> None:
                parsed = urllib.parse.urlsplit(self.path)
                params = urllib.parse.parse_qs(parsed.query)
                run_id = params.get("run", ["default"])[0]
                if parsed.path == "/rest":
                    payload = render_fixture_html("rest", run_id, sections=4)
                elif parsed.path.startswith("/page/"):
                    page_id = parsed.path.removeprefix("/page/")
                    payload = render_fixture_html(f"page-{page_id}", run_id, sections=24)
                else:
                    self.send_response(404)
                    self.end_headers()
                    return
                with owner._lock:
                    owner._requests_served += 1
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

            def do_POST(self) -> None:
                parsed = urllib.parse.urlsplit(self.path)
                length = int(self.headers.get("Content-Length", "0") or "0")
                if length > 0:
                    self.rfile.read(length)
                if parsed.path != "/ready":
                    self.send_response(404)
                    self.end_headers()
                    return
                params = urllib.parse.parse_qs(parsed.query)
                run_id = params.get("run", [""])[0]
                page_id = params.get("page", [""])[0]
                expected_nodes = 4 if page_id == "rest" else 24
                try:
                    nodes = int(params.get("nodes", ["0"])[0])
                except ValueError:
                    nodes = 0
                if run_id and page_id and nodes == expected_nodes:
                    now = time.monotonic()
                    with owner._cond:
                        owner._ready.setdefault(run_id, {})[page_id] = now
                        owner._cond.notify_all()
                self.send_response(204)
                self.end_headers()

        return Handler

    def __enter__(self) -> Self:
        self._thread.start()
        return self

    def __exit__(self, *_: object) -> None:
        self._server.shutdown()
        self._server.server_close()
        self._thread.join(timeout=5)

    def url(self, path: str, run_id: str) -> str:
        return f"http://127.0.0.1:{self.port}{path}?run={urllib.parse.quote(run_id)}"

    def wait_for_page(self, run_id: str, page_id: str, timeout: float) -> float | None:
        deadline = time.monotonic() + timeout
        with self._cond:
            while True:
                ts = self._ready.get(run_id, {}).get(page_id)
                if ts is not None:
                    return ts
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return None
                self._cond.wait(timeout=min(remaining, 0.2))

    def ready_count(self, run_id: str) -> int:
        with self._lock:
            return len(self._ready.get(run_id, {}))

    @property
    def requests_served(self) -> int:
        with self._lock:
            return self._requests_served


class _MacWindowProbe:
    """Zero-dependency CoreGraphics probe for screen lock and visible windows."""

    def __init__(self) -> None:
        self.cg = ctypes.CDLL("/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics")
        self.cf = ctypes.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
        self.libsystem = ctypes.CDLL("/usr/lib/libSystem.B.dylib")
        self.libsystem.responsibility_get_pid_responsible_for_pid.restype = ctypes.c_int
        self.libsystem.responsibility_get_pid_responsible_for_pid.argtypes = [ctypes.c_int]

        self.cg.CGSessionCopyCurrentDictionary.restype = ctypes.c_void_p
        self.cg.CGWindowListCopyWindowInfo.argtypes = [ctypes.c_uint32, ctypes.c_uint32]
        self.cg.CGWindowListCopyWindowInfo.restype = ctypes.c_void_p
        self.cf.CFArrayGetCount.argtypes = [ctypes.c_void_p]
        self.cf.CFArrayGetCount.restype = ctypes.c_long
        self.cf.CFArrayGetValueAtIndex.argtypes = [ctypes.c_void_p, ctypes.c_long]
        self.cf.CFArrayGetValueAtIndex.restype = ctypes.c_void_p
        self.cf.CFDictionaryGetValue.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        self.cf.CFDictionaryGetValue.restype = ctypes.c_void_p
        self.cf.CFStringCreateWithCString.argtypes = [
            ctypes.c_void_p,
            ctypes.c_char_p,
            ctypes.c_uint32,
        ]
        self.cf.CFStringCreateWithCString.restype = ctypes.c_void_p
        self.cf.CFNumberGetValue.argtypes = [ctypes.c_void_p, ctypes.c_long, ctypes.c_void_p]
        self.cf.CFNumberGetValue.restype = ctypes.c_bool
        self.cf.CFBooleanGetValue.argtypes = [ctypes.c_void_p]
        self.cf.CFBooleanGetValue.restype = ctypes.c_bool
        self.cf.CFRelease.argtypes = [ctypes.c_void_p]

        utf8 = 0x08000100
        self.k_locked = self.cf.CFStringCreateWithCString(None, b"CGSSessionScreenIsLocked", utf8)
        self.k_pid = self.cf.CFStringCreateWithCString(None, b"kCGWindowOwnerPID", utf8)
        self.k_layer = self.cf.CFStringCreateWithCString(None, b"kCGWindowLayer", utf8)
        self.k_bounds = self.cf.CFStringCreateWithCString(None, b"kCGWindowBounds", utf8)
        self.k_width = self.cf.CFStringCreateWithCString(None, b"Width", utf8)
        self.k_height = self.cf.CFStringCreateWithCString(None, b"Height", utf8)

    def _cf_int(self, ptr: int | None) -> int | None:
        if not ptr:
            return None
        out = ctypes.c_int64()
        if self.cf.CFNumberGetValue(ptr, 4, ctypes.byref(out)):
            return int(out.value)
        return None

    def _cf_float(self, ptr: int | None) -> float:
        if not ptr:
            return 0.0
        out = ctypes.c_double()
        if self.cf.CFNumberGetValue(ptr, 6, ctypes.byref(out)):
            return float(out.value)
        return 0.0

    def screen_is_locked(self) -> bool:
        sess = self.cg.CGSessionCopyCurrentDictionary()
        if not sess:
            return False
        try:
            val = self.cf.CFDictionaryGetValue(sess, self.k_locked)
            return bool(val and self.cf.CFBooleanGetValue(val))
        finally:
            self.cf.CFRelease(sess)

    def family_pids(self, root_pid: int) -> list[int]:
        out = subprocess.run(
            ["ps", "-axo", "pid=,ppid="],
            check=False,
            capture_output=True,
            text=True,
        ).stdout
        children: dict[int, list[int]] = {}
        all_pids: list[int] = []
        for line in out.splitlines():
            parts = line.split()
            if len(parts) != 2:
                continue
            try:
                pid, ppid = int(parts[0]), int(parts[1])
            except ValueError:
                continue
            all_pids.append(pid)
            children.setdefault(ppid, []).append(pid)
        members = {root_pid}
        stack = [root_pid]
        while stack:
            current = stack.pop()
            for child in children.get(current, ()):
                if child not in members:
                    members.add(child)
                    stack.append(child)
        for pid in all_pids:
            if pid in members:
                continue
            if self.libsystem.responsibility_get_pid_responsible_for_pid(pid) == root_pid:
                members.add(pid)
        return sorted(members)

    def has_window(self, pids: set[int]) -> bool:
        arr = self.cg.CGWindowListCopyWindowInfo(1, 0)
        if not arr:
            return False
        try:
            count = self.cf.CFArrayGetCount(arr)
            for idx in range(count):
                info = self.cf.CFArrayGetValueAtIndex(arr, idx)
                if self._cf_int(self.cf.CFDictionaryGetValue(info, self.k_layer)) != 0:
                    continue
                if self._cf_int(self.cf.CFDictionaryGetValue(info, self.k_pid)) not in pids:
                    continue
                bounds = self.cf.CFDictionaryGetValue(info, self.k_bounds)
                if not bounds:
                    continue
                width = self._cf_float(self.cf.CFDictionaryGetValue(bounds, self.k_width))
                height = self._cf_float(self.cf.CFDictionaryGetValue(bounds, self.k_height))
                if width >= WINDOW_MIN_SIZE[0] and height >= WINDOW_MIN_SIZE[1]:
                    return True
            return False
        finally:
            self.cf.CFRelease(arr)


def is_developer_id_signed(bundle: Path) -> bool:
    proc = subprocess.run(
        ["codesign", "--display", "--verbose=2", str(bundle)],
        check=False,
        capture_output=True,
        text=True,
    )
    return any(
        line.startswith("Authority=Developer ID Application")
        for line in proc.stderr.splitlines()
    )


def validate_isolated_bundle(bundle: Path, info: dict[str, Any]) -> None:
    signed_build = info.get("StaneneSignedBuild")
    if signed_build is True:
        raise RuntimeError(
            "bundle Info.plist has StaneneSignedBuild=true and ignores HOME; "
            "pass an ad-hoc release bundle from `cargo run -p xtask -- release`"
        )
    if signed_build is not False:
        raise RuntimeError(
            "bundle Info.plist is missing boolean StaneneSignedBuild=false; "
            "refusing to launch with temporary HOME"
        )
    if is_developer_id_signed(bundle):
        raise RuntimeError(
            "bundle has a Developer ID signature and ignores HOME; "
            "pass an ad-hoc release bundle from `cargo run -p xtask -- release`"
        )


def _pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


def _stop_family(probe: _MacWindowProbe, proc: subprocess.Popen[bytes]) -> None:
    pids = probe.family_pids(proc.pid)
    try:
        os.kill(proc.pid, signal.SIGTERM)
    except ProcessLookupError:
        pass
    deadline = time.monotonic() + 10.0
    while time.monotonic() < deadline:
        proc.poll()
        if not any(_pid_alive(pid) for pid in pids):
            return
        time.sleep(0.05)
    for pid in probe.family_pids(proc.pid):
        try:
            os.kill(pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        pass


def _prepare_scratch(scratch: Path, initial_url: str) -> dict[str, str]:
    support = scratch / "Library" / "Application Support" / "Stanene Browser"
    support.mkdir(parents=True, exist_ok=True)
    (support / "settings.json").write_text('{"onboarded": true}\n', encoding="utf-8")
    session = {
        "version": 1,
        "clean_exit": True,
        "windows": [
            {
                "current_space": 1,
                "active": {"today": 0},
                "spaces": [
                    {
                        "space": 1,
                        "today": [{"url": initial_url, "title": "", "last_used": 1}],
                        "last_active": {"today": 0},
                        "splits": [],
                    }
                ],
                "closed": [],
            }
        ],
        "little": [],
    }
    (support / "session.json").write_text(json.dumps(session) + "\n", encoding="utf-8")
    downloads = scratch / "Downloads"
    downloads.mkdir(exist_ok=True)
    env = dict(os.environ)
    env["HOME"] = str(scratch)
    env["STANENE_DOWNLOAD_DIR"] = str(downloads)
    return env


def _pid_command_lines(pids: list[int]) -> dict[int, str]:
    if not pids:
        return {}
    proc = subprocess.run(
        ["ps", "-p", ",".join(str(pid) for pid in pids), "-o", "pid=,args="],
        check=False,
        capture_output=True,
        text=True,
    )
    out: dict[int, str] = {}
    for line in proc.stdout.splitlines():
        parts = line.strip().split(None, 1)
        if len(parts) == 2 and parts[0].isdigit():
            out[int(parts[0])] = parts[1]
    return out


def _measure_footprint(probe: _MacWindowProbe, root_pid: int) -> dict[str, Any]:
    raw_pids = probe.family_pids(root_pid)
    if not raw_pids:
        raise RuntimeError("no running processes in browser family")
    pid_args = _pid_command_lines(raw_pids)
    proc = subprocess.run(
        ["footprint", *(str(pid) for pid in raw_pids)],
        check=False,
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"footprint failed ({proc.returncode}): {proc.stderr.strip()}")
    parsed = parse_footprint(proc.stdout, pid_args=pid_args)
    if parsed["processes"] == 0 or parsed["total_mb"] <= 0:
        raise RuntimeError("footprint returned 0 processes or 0 MB")
    if not any(entry["pid"] == root_pid for entry in parsed["entries"]):
        raise RuntimeError(f"footprint output missing browser root pid {root_pid}")
    return parsed


def _wait_window(
    probe: _MacWindowProbe,
    proc: subprocess.Popen[bytes],
    started: float,
    timeout: float = 60.0,
) -> float:
    deadline = started + timeout
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            raise RuntimeError(f"browser exited early with code {proc.returncode}")
        if probe.has_window(set(probe.family_pids(proc.pid))):
            return time.monotonic() - started
        time.sleep(0.005)
    raise TimeoutError("timed out waiting for Stanene window")


def _machine_metadata() -> dict[str, Any]:
    def sysctl(key: str) -> str:
        proc = subprocess.run(
            ["sysctl", "-n", key],
            check=False,
            capture_output=True,
            text=True,
        )
        return proc.stdout.strip()

    mem_bytes = int(sysctl("hw.memsize") or "0")
    load_avg = [round(x, 2) for x in os.getloadavg()] if hasattr(os, "getloadavg") else []
    return {
        "model": sysctl("hw.model"),
        "chip": sysctl("machdep.cpu.brand_string"),
        "cpu_count": os.cpu_count() or 0,
        "memory_gb": round(mem_bytes / (1024**3)) if mem_bytes else 0,
        "macos": platform.mac_ver()[0],
        "load_avg": load_avg,
        "ci": bool(os.environ.get("GITHUB_ACTIONS")),
    }


def _cef_kind(bundle: Path) -> str:
    marker = (
        bundle
        / "Contents"
        / "Frameworks"
        / "Chromium Embedded Framework.framework"
        / "Resources"
        / "stanene-cef-build.json"
    )
    return "codecs" if marker.is_file() else "stock"


def measure_bundle(
    bundle: Path,
    *,
    launches: int,
    weighings: int,
    settle_one: float,
    settle_ten: float,
    tab_timeout: float,
) -> dict[str, Any]:
    if sys.platform != "darwin":
        raise RuntimeError("measure requires macOS")
    bundle = bundle.resolve()
    info_path = bundle / "Contents" / "Info.plist"
    if not info_path.is_file():
        raise RuntimeError(f"missing bundle Info.plist at {info_path}")
    with info_path.open("rb") as fh:
        info = plistlib.load(fh)
    validate_isolated_bundle(bundle, info)
    executable = str(bundle / "Contents" / "MacOS" / info["CFBundleExecutable"])
    version = str(info.get("CFBundleShortVersionString", "unknown"))

    probe = _MacWindowProbe()
    if probe.screen_is_locked():
        raise RuntimeError("screen is locked; unlock before measuring windows")

    errors: list[str] = []
    launch_window_samples: list[float] = []
    launch_page_samples: list[float] = []
    one_tab_runs: list[dict[str, Any]] = []
    ten_tab_runs: list[dict[str, Any]] = []

    with LocalBenchServer() as server:
        for attempt in range(launches + 1):
            run_id = f"launch-{attempt}"
            scratch = Path(tempfile.mkdtemp(prefix="stanene-bench-"))
            proc: subprocess.Popen[bytes] | None = None
            try:
                url = server.url("/rest", run_id)
                env = _prepare_scratch(scratch, url)
                started = time.monotonic()
                proc = subprocess.Popen(
                    [executable],
                    env=env,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    start_new_session=True,
                )
                window_s = _wait_window(probe, proc, started)
                ready_ts = server.wait_for_page(run_id, "rest", tab_timeout)
                if ready_ts is None:
                    raise TimeoutError(f"launch {attempt}: /rest never beaconed /ready")
                first_page_s = ready_ts - started
                if proc.poll() is not None:
                    raise RuntimeError(f"launch {attempt}: exited with {proc.returncode}")
                tag = " (warm-up, not kept)" if attempt == 0 else ""
                print(
                    f"  launch {attempt}: window {window_s:.3f}s, first-page {first_page_s:.3f}s{tag}",
                    flush=True,
                )
                if attempt > 0:
                    launch_window_samples.append(window_s)
                    launch_page_samples.append(first_page_s)
            except (OSError, RuntimeError, TimeoutError) as exc:
                errors.append(f"{run_id}: {exc}")
                print(f"  ERROR {run_id}: {exc}", flush=True)
            finally:
                if proc is not None:
                    _stop_family(probe, proc)
                shutil.rmtree(scratch, ignore_errors=True)
                time.sleep(1.0)

        for idx in range(weighings):
            run_id = f"one-{idx}"
            scratch = Path(tempfile.mkdtemp(prefix="stanene-bench-"))
            proc = None
            try:
                url = server.url("/rest", run_id)
                env = _prepare_scratch(scratch, url)
                started = time.monotonic()
                proc = subprocess.Popen(
                    [executable],
                    env=env,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    start_new_session=True,
                )
                _wait_window(probe, proc, started)
                if server.wait_for_page(run_id, "rest", tab_timeout) is None:
                    raise TimeoutError(f"{run_id}: /rest never beaconed /ready")
                time.sleep(settle_one)
                if proc.poll() is not None:
                    raise RuntimeError(f"{run_id}: exited before footprint ({proc.returncode})")
                mem = _measure_footprint(probe, proc.pid)
                ready = server.ready_count(run_id)
                one_tab_runs.append(
                    {
                        "mb": mem["total_mb"],
                        "processes": mem["processes"],
                        "ready_pages": ready,
                        "by_role_mb": mem["by_role_mb"],
                    }
                )
                print(
                    f"  one-tab {idx + 1}/{weighings}: {mem['total_mb']:.1f} MB "
                    f"({mem['processes']} procs, ready={ready}, roles={mem['by_role_mb']})",
                    flush=True,
                )
            except (OSError, RuntimeError, TimeoutError) as exc:
                errors.append(f"{run_id}: {exc}")
                print(f"  ERROR {run_id}: {exc}", flush=True)
            finally:
                if proc is not None:
                    _stop_family(probe, proc)
                shutil.rmtree(scratch, ignore_errors=True)
                time.sleep(1.0)

        for idx in range(weighings):
            run_id = f"ten-{idx}"
            scratch = Path(tempfile.mkdtemp(prefix="stanene-bench-"))
            proc = None
            try:
                env = _prepare_scratch(scratch, server.url("/page/0", run_id))
                started = time.monotonic()
                proc = subprocess.Popen(
                    [executable],
                    env=env,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    start_new_session=True,
                )
                _wait_window(probe, proc, started)
                if server.wait_for_page(run_id, "page-0", tab_timeout) is None:
                    raise TimeoutError(f"{run_id}: page-0 never beaconed /ready")
                for page_idx in range(1, DEFAULT_TEN_COUNT):
                    opener = subprocess.Popen(
                        [executable, server.url(f"/page/{page_idx}", run_id)],
                        env=env,
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        start_new_session=True,
                    )
                    try:
                        if server.wait_for_page(run_id, f"page-{page_idx}", tab_timeout) is None:
                            raise TimeoutError(f"{run_id}: page-{page_idx} never beaconed /ready")
                    finally:
                        try:
                            opener.wait(timeout=5)
                        except subprocess.TimeoutExpired:
                            opener.kill()
                            opener.wait(timeout=5)
                time.sleep(settle_ten)
                if proc.poll() is not None:
                    raise RuntimeError(f"{run_id}: exited before footprint ({proc.returncode})")
                mem = _measure_footprint(probe, proc.pid)
                ready = server.ready_count(run_id)
                ten_tab_runs.append(
                    {
                        "mb": mem["total_mb"],
                        "processes": mem["processes"],
                        "ready_pages": ready,
                        "by_role_mb": mem["by_role_mb"],
                    }
                )
                print(
                    f"  ten-tabs {idx + 1}/{weighings}: {mem['total_mb']:.1f} MB "
                    f"({mem['processes']} procs, ready={ready}/{DEFAULT_TEN_COUNT}, "
                    f"roles={mem['by_role_mb']})",
                    flush=True,
                )
            except (OSError, RuntimeError, TimeoutError) as exc:
                errors.append(f"{run_id}: {exc}")
                print(f"  ERROR {run_id}: {exc}", flush=True)
            finally:
                if proc is not None:
                    _stop_family(probe, proc)
                shutil.rmtree(scratch, ignore_errors=True)
                time.sleep(1.0)

        requests_served = server.requests_served

    return {
        "schema": 1,
        "measured_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "machine": _machine_metadata(),
        "bundle": {
            "name": bundle.name,
            "version": version,
            "cef_kind": _cef_kind(bundle),
        },
        "config": {
            "launches": launches,
            "weighings": weighings,
            "settle_one_s": settle_one,
            "settle_ten_s": settle_ten,
            "ten_tab_count": DEFAULT_TEN_COUNT,
        },
        "requests_served": requests_served,
        "errors": errors,
        "metrics": {
            "launch_window_s": summarize_metric(launch_window_samples, decimals=3),
            "launch_first_page_s": summarize_metric(launch_page_samples, decimals=3),
            "one_tab_mb": summarize_metric([r["mb"] for r in one_tab_runs], decimals=1),
            "ten_tabs_mb": summarize_metric([r["mb"] for r in ten_tab_runs], decimals=1),
        },
        "runs": {
            "one_tab": one_tab_runs,
            "ten_tabs": ten_tab_runs,
        },
    }


def evaluate_budgets(results: dict[str, Any], budgets: dict[str, Any]) -> tuple[bool, list[str], str]:
    integrity_failures: list[str] = []
    budget_overruns: list[str] = []
    mode = str(budgets.get("mode", "enforce"))
    if mode not in {"enforce", "report"}:
        integrity_failures.append(f"invalid budget mode: {mode!r}")

    errors = results.get("errors", [])
    if errors:
        integrity_failures.append(f"benchmark recorded {len(errors)} error(s): {errors[0]}")

    metrics = results.get("metrics", {})
    min_launches = int(budgets.get("min_launches", 5))
    min_weighings = int(budgets.get("min_weighings", 5))
    for key in ("launch_window_s", "launch_first_page_s"):
        count = int(metrics.get(key, {}).get("count", 0))
        if count < min_launches:
            integrity_failures.append(f"{key} has {count} sample(s), expected at least {min_launches}")
    for key in ("one_tab_mb", "ten_tabs_mb"):
        count = int(metrics.get(key, {}).get("count", 0))
        if count < min_weighings:
            integrity_failures.append(
                f"{key} has {count} sample(s), expected at least {min_weighings}"
            )

    runs = results.get("runs", {})
    for idx, run in enumerate(runs.get("one_tab", [])):
        if run.get("ready_pages") != 1:
            integrity_failures.append(f"one_tab[{idx}] ready_pages={run.get('ready_pages')}, expected 1")
        if int(run.get("processes", 0)) < 2:
            integrity_failures.append(
                f"one_tab[{idx}] processes={run.get('processes')}, expected >= 2"
            )
    expected_ten = int(results.get("config", {}).get("ten_tab_count", DEFAULT_TEN_COUNT))
    for idx, run in enumerate(runs.get("ten_tabs", [])):
        if run.get("ready_pages") != expected_ten:
            integrity_failures.append(
                f"ten_tabs[{idx}] ready_pages={run.get('ready_pages')}, expected {expected_ten}"
            )
        if int(run.get("processes", 0)) < 2:
            integrity_failures.append(
                f"ten_tabs[{idx}] processes={run.get('processes')}, expected >= 2"
            )

    one_med = metrics.get("one_tab_mb", {}).get("median")
    ten_med = metrics.get("ten_tabs_mb", {}).get("median")
    if one_med is not None and ten_med is not None and ten_med < one_med:
        integrity_failures.append(
            f"physical sanity failed: ten_tabs_mb ({ten_med}) < one_tab_mb ({one_med})"
        )

    limits = budgets.get("limits", {})
    rows = [
        "| Metric | Median | Range (min..max) | Spread | Budget | Status |",
        "|---|---:|---:|---:|---:|---|",
    ]
    units = {
        "launch_window_s": "s",
        "launch_first_page_s": "s",
        "one_tab_mb": "MB",
        "ten_tabs_mb": "MB",
    }
    for key in METRIC_KEYS:
        stat = metrics.get(key, {})
        med = stat.get("median")
        lo = stat.get("min")
        hi = stat.get("max")
        spread_pct = stat.get("spread_pct")
        limit = limits.get(key)
        unit = units[key]
        if med is None:
            status = "FAIL (no data)"
            integrity_failures.append(f"{key} missing median")
            med_s = range_s = spread_s = "-"
        else:
            if float(med) <= 0 or (lo is not None and float(lo) <= 0):
                integrity_failures.append(f"{key} recorded non-positive value ({lo}..{hi})")
            med_s = f"{med} {unit}"
            range_s = f"{lo}..{hi} {unit}"
            spread_s = f"{spread_pct}%"
            if limit is None:
                if mode == "enforce":
                    status = "FAIL (missing limit)"
                    integrity_failures.append(f"{key} missing limit in enforce mode")
                else:
                    status = "RECORDED"
            elif float(limit) <= 0:
                status = "FAIL (invalid limit)"
                integrity_failures.append(f"{key} limit must be positive, got {limit}")
            elif med <= float(limit):
                status = "PASS"
            else:
                status = "OVER"
                budget_overruns.append(f"{key} median {med} {unit} exceeds budget {limit} {unit}")
        budget_s = f"<= {limit} {unit}" if limit is not None else "uncalibrated"
        rows.append(f"| `{key}` | {med_s} | {range_s} | {spread_s} | {budget_s} | {status} |")

    machine = results.get("machine", {})
    ten_runs = runs.get("ten_tabs", [])
    role_summary = ""
    if ten_runs and ten_runs[0].get("by_role_mb"):
        median_run = sorted(ten_runs, key=lambda run: run["mb"])[len(ten_runs) // 2]
        sample_roles = median_run["by_role_mb"]
        parts = [f"{role}={mb} MB" for role, mb in sorted(sample_roles.items())]
        role_summary = f"\n- 10-tab memory by process role: {', '.join(parts)}"

    failures = [*integrity_failures, *budget_overruns]
    summary = (
        f"## Stanene launch and memory benchmark (`mode={mode}`)\n\n"
        + "\n".join(rows)
        + "\n\n"
        + f"- Machine: `{machine.get('model', 'unknown')}`, `{machine.get('chip', 'unknown')}`, "
        + f"{machine.get('cpu_count', '?')} CPUs, {machine.get('memory_gb', '?')} GB RAM, "
        + f"macOS {machine.get('macos', '?')}, load {machine.get('load_avg', [])}\n"
        + f"- Proof: {results.get('requests_served', 0)} local HTTP requests served, "
        + f"{len(errors)} error(s)"
        + role_summary
        + "\n"
    )
    if failures:
        summary += "\n### Findings\n" + "\n".join(f"- {item}" for item in failures) + "\n"

    passed = (not integrity_failures and not budget_overruns) if mode == "enforce" else (not integrity_failures)
    return passed, failures, summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_measure = sub.add_parser("measure", help="Run launch and memory benchmarks on a bundle")
    p_measure.add_argument("--bundle", type=Path, required=True)
    p_measure.add_argument("--out", type=Path, required=True)
    p_measure.add_argument("--launches", type=int, default=5)
    p_measure.add_argument("--weighings", type=int, default=5)
    p_measure.add_argument("--settle-one", type=float, default=6.0)
    p_measure.add_argument("--settle-ten", type=float, default=10.0)
    p_measure.add_argument("--tab-timeout", type=float, default=20.0)

    p_check = sub.add_parser("check", help="Evaluate benchmark JSON against budgets")
    p_check.add_argument("--results", type=Path, required=True)
    p_check.add_argument("--budgets", type=Path, required=True)
    p_check.add_argument("--summary", type=Path, default=None)

    args = parser.parse_args(argv)
    if args.cmd == "measure":
        if args.launches < 1 or args.weighings < 1:
            parser.error("--launches and --weighings must be at least 1")
        if args.settle_one < 0 or args.settle_ten < 0 or args.tab_timeout <= 0:
            parser.error("--settle-one/--settle-ten must be >= 0 and --tab-timeout must be > 0")
        result = measure_bundle(
            args.bundle,
            launches=args.launches,
            weighings=args.weighings,
            settle_one=args.settle_one,
            settle_ten=args.settle_ten,
            tab_timeout=args.tab_timeout,
        )
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
        print(f"Wrote {args.out}")
        return 1 if result["errors"] else 0

    results = json.loads(args.results.read_text(encoding="utf-8"))
    budgets = json.loads(args.budgets.read_text(encoding="utf-8"))
    passed, failures, summary = evaluate_budgets(results, budgets)
    print(summary)
    if args.summary is not None:
        with args.summary.open("a", encoding="utf-8") as fh:
            fh.write(summary)
    if not passed:
        for item in failures:
            print(f"FAIL: {item}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
