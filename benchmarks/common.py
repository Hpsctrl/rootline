"""Shared helpers for the Rootline benchmark suite (standard library only).

Every number in BENCHMARKS.md comes from these helpers running against real
stores on this machine. No API keys, no network.
"""
import json
import math
import re
import statistics
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from rootline import relate  # noqa: E402

SEED = ROOT / "data" / "seed.json"
STORE = ROOT / "store" / "rootline.rl"
WORK = ROOT / "benchmarks" / ".work"
RESULTS = ROOT / "benchmarks" / "results"
WORK.mkdir(parents=True, exist_ok=True)


def percentile(values, p):
    """Nearest-rank percentile (p in 0..100). Small n, no interpolation."""
    if not values:
        return None
    ordered = sorted(values)
    rank = max(1, math.ceil(p / 100.0 * len(ordered)))
    return ordered[rank - 1]


def summarize(values):
    """p50/p95/min/max for a list of milliseconds, rounded for reporting."""
    clean = [v for v in values if v is not None]
    if not clean:
        return {"n": 0, "p50": None, "p95": None, "min": None, "max": None}
    return {
        "n": len(clean),
        "p50": round(percentile(clean, 50), 2),
        "p95": round(percentile(clean, 95), 2),
        "min": round(min(clean), 2),
        "max": round(max(clean), 2),
        "mean": round(statistics.fmean(clean), 2),
    }


def store_bytes(path):
    """On-disk size of a store: one file, or every file in a directory store."""
    path = Path(path)
    if path.is_file():
        return path.stat().st_size
    return sum(p.stat().st_size for p in path.rglob("*") if p.is_file())


def query(cypher, params=None, database=STORE, mode="envelope"):
    """Run one statement through the Relate CLI and return (rows, engine_ms, wall_ms)."""
    started = time.perf_counter()
    env = relate.query_envelope(cypher, params=params, database=database,
                                timeout=None) if mode == "envelope" else None
    wall = (time.perf_counter() - started) * 1000
    if env is None:
        rows = relate.query(cypher, params=params, database=database)
        return rows, None, wall
    return env.get("rows") or [], env.get("timings", {}).get("elapsed_ms"), wall


def cli_info_wall(database=STORE, repeats=1):
    """Wall time of `relate info`, which reads metadata without opening the graph."""
    exe = relate.relate_bin()
    times = []
    for _ in range(repeats):
        started = time.perf_counter()
        proc = subprocess.run([exe, "info", "--database", str(database)],
                              capture_output=True, text=True, encoding="utf-8",
                              errors="replace")
        times.append((time.perf_counter() - started) * 1000)
        if proc.returncode != 0:
            raise RuntimeError(proc.stderr.strip() or proc.stdout.strip())
    return times


def timed_query(cypher, params=None, database=STORE, repeats=5):
    """Repeat one query; return rows (stable) plus per-run engine and wall ms."""
    engine, wall, answers = [], [], []
    for _ in range(repeats):
        rows, engine_ms, wall_ms = query(cypher, params=params, database=database)
        answers.append(json.dumps(rows, sort_keys=True))
        wall.append(wall_ms)
        if engine_ms is not None:
            engine.append(engine_ms)
    if len(set(answers)) != 1:
        raise RuntimeError(f"answer changed across repeats: {cypher}")
    return json.loads(answers[0]), engine, wall


def scaled_seed(seed, scale):
    """Replicate a seed graph `scale` times as disjoint components.

    Every id gets a ``~k`` suffix so copies never merge. Edge endpoints are
    normalized to ``Label:raw-id`` first (the form build.py resolves without
    the node index), then suffixed the same way. A 1x copy is identical to the
    original data, so per-copy answers must not change.
    """
    label_of = {n["id"]: n["label"] for n in seed["nodes"]}

    def endpoint(ref, k):
        if isinstance(ref, str) and ":" in ref:
            label, raw = ref.split(":", 1)
        else:
            label, raw = label_of.get(ref), ref
        return f"{label}:{raw}~{k}" if label else ref

    out = dict(seed)
    nodes, edges = [], []
    for k in range(scale):
        for node in seed["nodes"]:
            copy = dict(node)
            copy["id"] = f"{node['id']}~{k}"
            nodes.append(copy)
        for edge in seed["edges"]:
            copy = dict(edge)
            copy["from"] = endpoint(edge["from"], k)
            copy["to"] = endpoint(edge["to"], k)
            edges.append(copy)
    out["nodes"] = nodes
    out["edges"] = edges
    return out


def load_seed():
    return json.loads(SEED.read_text(encoding="utf-8"))


def query_cmd(cypher, database=STORE):
    """The exact CLI command the benchmark times, as an argv list."""
    return [relate.relate_bin(), "query", cypher, "--database", str(database),
            "--mode", "envelope", "--read-only"]


# --- Memory -----------------------------------------------------------------
# Relate keeps the whole graph in memory (no buffer pool, no spill to disk), so
# the process peak is the real footprint, not the on-disk file. These helpers
# measure both the engine's own logical size and the OS peak working set of one
# child process. Standard library only: psapi via ctypes on Windows, getrusage
# on POSIX.

def _windows_peak_bytes(proc):
    import ctypes
    import ctypes.wintypes as wt

    class Counters(ctypes.Structure):
        _fields_ = [
            ("cb", wt.DWORD), ("PageFaultCount", wt.DWORD),
            ("PeakWorkingSetSize", ctypes.c_size_t), ("WorkingSetSize", ctypes.c_size_t),
            ("QuotaPeakPagedPoolUsage", ctypes.c_size_t), ("QuotaPagedPoolUsage", ctypes.c_size_t),
            ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t), ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
            ("PagefileUsage", ctypes.c_size_t), ("PeakPagefileUsage", ctypes.c_size_t),
        ]

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    psapi = ctypes.WinDLL("psapi", use_last_error=True)
    kernel32.OpenProcess.restype = wt.HANDLE
    psapi.GetProcessMemoryInfo.argtypes = [wt.HANDLE, ctypes.POINTER(Counters), wt.DWORD]

    handle = int(getattr(proc, "_handle", 0)) or kernel32.OpenProcess(0x0400 | 0x0010, False, proc.pid)
    owned = handle != int(getattr(proc, "_handle", 0) or 0)
    peak = 0
    try:
        while proc.poll() is None:
            c = Counters()
            c.cb = ctypes.sizeof(Counters)
            if handle and psapi.GetProcessMemoryInfo(handle, ctypes.byref(c), c.cb):
                peak = max(peak, c.PeakWorkingSetSize)
            time.sleep(0.002)
        c = Counters()
        c.cb = ctypes.sizeof(Counters)
        if handle and psapi.GetProcessMemoryInfo(handle, ctypes.byref(c), c.cb):
            peak = max(peak, c.PeakWorkingSetSize)
    finally:
        if owned and handle:
            kernel32.CloseHandle(handle)
    return peak


def _posix_peak_bytes(cmd):
    import resource
    # ru_maxrss is the running maximum over every waited-for child, so it is
    # exact for the largest child so far; scales are measured smallest first.
    subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    rss = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss
    return rss * (1024 if sys.platform.startswith("linux") else 1)


def peak_process_mb(cmd, repeats=3):
    """Peak process memory (MB) for one command, summarized over repeats."""
    values = []
    for _ in range(repeats):
        if sys.platform == "win32":
            proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            peak = _windows_peak_bytes(proc)
            proc.wait()
        else:
            peak = _posix_peak_bytes(cmd)
        values.append(peak / 1e6)
    return summarize(values)


def peak_info_mb(database=STORE, repeats=3):
    """Peak memory of `relate info`: metadata only, the graph is never opened."""
    cmd = [relate.relate_bin(), "info", "--database", str(database)]
    return peak_process_mb(cmd, repeats=repeats)


def peak_query_mb(cypher, database=STORE, repeats=3):
    """Peak memory of one query process: opening the store loads the graph."""
    return peak_process_mb(query_cmd(cypher, database), repeats=repeats)


def logical_graph_bytes(store, probe_path):
    """The engine's own logical size of a store, in bytes.

    Documented method: open a copy with `--load` and a 1-byte
    `--logical-graph-size-limit`, then parse the capacity refusal. Nothing is
    written to the original store, and the copy is deleted afterwards.
    """
    probe_path = Path(probe_path)
    if probe_path.exists():
        probe_path.unlink()
    cmd = [relate.relate_bin(), "--load", str(store), "--database", str(probe_path),
           "--logical-graph-size-limit", "1", "--mode", "envelope", "CREATE (:MemoryProbe)"]
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    text = (proc.stdout or "") + "\n" + (proc.stderr or "")
    try:
        probe_path.unlink(missing_ok=True)
    except OSError:
        pass
    match = re.search(r"used=(\d+)", text)
    if not match:
        raise RuntimeError(f"no logical size in capacity refusal (exit {proc.returncode}): {text.strip()}")
    return int(match.group(1))
