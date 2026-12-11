"""Warm vs cold: one-shot CLI processes vs one native HTTP Query API server.

Turn 11 made the web app hold one `relate serve --http` process open instead
of spawning a fresh `relate query` process per request, and `bench/
api_latency.py` measured that sequentially. This suite (Turn 12) brings the
measurement inside `benchmarks/` so the one-command suite reproduces it, and
adds the dimension rigour requires:

  sequential   the same 11 statements both ways (rows must be identical),
               with p50/p95, engine ms, and the median speedup
  open cost    wall time to start the warm server, and how many requests it
               takes before the warm path has paid for that open
  concurrency  a mixed light workload at 1/4/8 client workers: throughput,
               per-request p50/p95, errors and answer mismatches; plus the
               same idea on the CLI path (parallel one-shot processes)

Run standalone:  python benchmarks/warm.py [--quick]
No API keys, no network beyond loopback to the server this script starts.
"""
import argparse
import statistics
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from benchmarks import common  # noqa: E402
from bench.api_latency import battery, norm  # noqa: E402
from rootline import relate  # noqa: E402

# Light statements for the concurrency workload (the engine-cheap rows of the
# battery): a point lookup, the headline clearance read, its song-side gaps,
# and the shortest bridge. The heavy hybrid row is measured sequentially,
# where its engine time is the honest floor.
LIGHT_LABELS = ("song by id", "clearance summary", "clearance gaps (song side)",
                "shortest bridge")
MIN_MEDIAN_SPEEDUP = 3.0


def _timed(fn, repeats):
    times, last = [], None
    for _ in range(repeats):
        started = time.perf_counter()
        last = fn()
        times.append((time.perf_counter() - started) * 1000.0)
    return times, last


def _open_cost(opens=3):
    """Wall ms to start one warm server and answer discovery, median of opens."""
    values = []
    for _ in range(opens):
        started = time.perf_counter()
        relate.open_http()
        try:
            relate.query("MATCH (n) RETURN count(n) AS v")
        finally:
            values.append((time.perf_counter() - started) * 1000.0)
            relate.close_http()
    return common.summarize(values)


def _concurrency(per_worker, levels=(1, 4, 8)):
    rows = []
    light = {label: (c, p) for label, c, p in battery() if label in LIGHT_LABELS}
    wanted = {label: norm(relate.query(c, params=p)) for label, (c, p) in light.items()}

    def run_level(workers):
        total = workers * per_worker

        def job(i):
            label = LIGHT_LABELS[i % len(LIGHT_LABELS)]
            cypher, params = light[label]
            started = time.perf_counter()
            try:
                got = relate.query(cypher, params=params)
                ok = norm(got) == wanted[label]
                return (time.perf_counter() - started) * 1000.0, ok, None
            except Exception as exc:  # noqa: BLE001 - counted, reported, fails the run
                return (time.perf_counter() - started) * 1000.0, False, str(exc)

        started = time.perf_counter()
        with ThreadPoolExecutor(max_workers=workers) as pool:
            results = list(pool.map(job, range(total)))
        elapsed = time.perf_counter() - started
        latencies = [r[0] for r in results]
        return {
            "backend": "http-warm",
            "workers": workers,
            "total": total,
            "elapsed_s": round(elapsed, 3),
            "throughput_per_s": round(total / elapsed, 1) if elapsed else None,
            "latency_ms": common.summarize(latencies),
            "errors": sum(1 for r in results if r[2] is not None),
            "mismatches": sum(1 for r in results if r[2] is None and not r[1]),
        }

    for workers in levels:
        rows.append(run_level(workers))

    # The CLI path under the same client parallelism: parallel one-shot
    # processes, 2 requests per worker on the cheapest statement.
    label, cypher, params = battery()[0]
    workers, per_worker = 8, 2
    total = workers * per_worker

    def cli_job(_i):
        started = time.perf_counter()
        try:
            relate.query_cli(cypher, params=params, database=common.STORE)
            return (time.perf_counter() - started) * 1000.0, True, None
        except Exception as exc:  # noqa: BLE001
            return (time.perf_counter() - started) * 1000.0, False, str(exc)

    started = time.perf_counter()
    with ThreadPoolExecutor(max_workers=workers) as pool:
        results = list(pool.map(cli_job, range(total)))
    elapsed = time.perf_counter() - started
    rows.append({
        "backend": "cli-cold",
        "workers": workers,
        "total": total,
        "elapsed_s": round(elapsed, 3),
        "throughput_per_s": round(total / elapsed, 1) if elapsed else None,
        "latency_ms": common.summarize([r[0] for r in results]),
        "errors": sum(1 for r in results if r[2] is not None),
        "mismatches": sum(1 for r in results if r[2] is None and not r[1]),
    })
    return rows


def run(repeats=5, per_worker=30, opens=3):
    open_summary = _open_cost(opens=opens)
    backend = relate.open_http()
    try:
        sequential = []
        for label, cypher, params in battery():
            # one untimed warm-up each, so plan cache and connection setup stay
            # out of the medians (same discipline as bench/api_latency.py)
            relate.query_cli(cypher, params=params, database=common.STORE)
            relate.query(cypher, params=params, database=common.STORE)
            cli_times, cli_rows = _timed(
                lambda c=cypher, p=params: relate.query_cli(c, params=p, database=common.STORE),
                repeats)
            http_times, envelope = _timed(
                lambda c=cypher, p=params: relate.query_envelope(c, params=p, database=common.STORE),
                repeats)
            # engine execute_ms from one extra warm envelope (untimed here).
            env = relate.query_envelope(cypher, params=params, database=common.STORE)
            execute_ms = (env.get("timings") or {}).get("execute_ms")
            sequential.append({
                "label": label,
                "cli_ms": common.summarize(cli_times),
                "http_ms": common.summarize(http_times),
                "engine_execute_ms": execute_ms,
                "median_speedup": round(
                    statistics.median(cli_times) / statistics.median(http_times), 1)
                if http_times and statistics.median(http_times) else None,
                "same_rows": norm(envelope.get("rows") or []) == norm(cli_rows),
            })

        cold_median = statistics.median(s["cli_ms"]["p50"] for s in sequential)
        warm_median = statistics.median(s["http_ms"]["p50"] for s in sequential)
        saving = cold_median - warm_median
        breakeven = None
        if saving > 0 and open_summary["p50"]:
            breakeven = int(open_summary["p50"] // saving) + 1
        concurrency = _concurrency(per_worker=per_worker)
        return {
            "open_ms": open_summary,
            "sequential": sequential,
            "median_cli_ms": round(cold_median, 2),
            "median_http_ms": round(warm_median, 2),
            "median_speedup": round(cold_median / warm_median, 1) if warm_median else None,
            "breakeven_requests": breakeven,
            "concurrency": concurrency,
            "repeats": repeats,
            "per_worker": per_worker,
        }
    finally:
        relate.close_http()


def report(result):
    print("## Warm vs cold: one-shot CLI vs one native HTTP server\n")
    print(f"Warm server open (start + first answer) p50: **{result['open_ms']['p50']:.1f} ms** "
          f"(n={result['open_ms']['n']}). At the median per-request saving "
          f"({result['median_cli_ms']:.1f} - {result['median_http_ms']:.2f} ms) the open "
          f"is paid back after **{result['breakeven_requests']} requests**.\n")
    print("| query | CLI p50 ms | HTTP p50 ms | HTTP p95 ms | engine execute ms | speedup | same rows |")
    print("|---|---:|---:|---:|---:|---:|:---:|")
    for s in result["sequential"]:
        eng = "-" if s["engine_execute_ms"] is None else f"{s['engine_execute_ms']:.2f}"
        print(f"| {s['label']} | {s['cli_ms']['p50']:.1f} | {s['http_ms']['p50']:.2f} "
              f"| {s['http_ms']['p95']:.2f} | {eng} | {s['median_speedup']:.1f}x "
              f"| {'yes' if s['same_rows'] else 'NO'} |")
    print(f"\nMedian across {len(result['sequential'])} statements: "
          f"**{result['median_cli_ms']:.1f} ms -> {result['median_http_ms']:.2f} ms "
          f"({result['median_speedup']:.1f}x)**.\n")
    print("### Concurrency: mixed light workload (song, clearance, gaps, bridge)\n")
    print("| backend | workers | requests | elapsed s | req/s | latency p50 ms | latency p95 ms | errors | mismatches |")
    print("|---|---:|---:|---:|---:|---:|---:|---:|---:|")
    for c in result["concurrency"]:
        print(f"| {c['backend']} | {c['workers']} | {c['total']} | {c['elapsed_s']:.2f} "
              f"| {c['throughput_per_s']:.1f} | {c['latency_ms']['p50']:.2f} "
              f"| {c['latency_ms']['p95']:.2f} | {c['errors']} | {c['mismatches']} |")
    print()


def ok(result):
    return (all(s["same_rows"] for s in result["sequential"])
            and (result["median_speedup"] or 0) >= MIN_MEDIAN_SPEEDUP
            and all(c["errors"] == 0 and c["mismatches"] == 0
                    for c in result["concurrency"]))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--quick", action="store_true", help="fewer repeats and requests")
    ap.add_argument("--runs", type=int, default=None, help="sequential repeats per statement")
    args = ap.parse_args()
    result = run(repeats=args.runs or (3 if args.quick else 5),
                 per_worker=10 if args.quick else 30)
    report(result)
    print("WARM PASSED" if ok(result) else "WARM FAILED")
    sys.exit(0 if ok(result) else 1)
