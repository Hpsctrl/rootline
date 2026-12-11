"""Measure the web app's query backend: one-shot CLI vs the native HTTP server.

    python bench/api_latency.py [--db store/rootline.rl] [--runs 5]

Before: server.py ran one `relate query` process per API request - a full
process start and store open every time. After: one `relate serve --http`
process holds the store open (Neo4j Query API v2 shape) and every request is
a JSON POST. This script runs the same statements both ways on the same store,
checks the answers are identical, and prints per-query medians. Exit code 1 if
any answer differs or the median speedup is below --min-speedup.

The in-suite version (p50/p95, warm-open breakeven, concurrency) is
benchmarks/warm.py, run by benchmarks/run_benchmarks.py --suite warm.
"""
import argparse
import json
import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from rootline import fingerprint, queries, relate, search  # noqa: E402

DEMO = "bccaafb3-83a7-406e-aaf7-a03408122e3c"   # Blow My Speakers Up
THINK = "627d6732-e616-41d8-86cd-69d97c2c4d1d"  # Think (About It)
AMEN = "61ef31c0-d65b-4d76-b9bb-80eec6e107de"   # Amen, Brother


def norm(rows):
    def clean(value):
        if isinstance(value, float):
            return round(value, 6)
        if isinstance(value, dict):
            return {k: clean(v) for k, v in value.items()}
        if isinstance(value, (list, tuple)):
            return [clean(v) for v in value]
        return value
    return json.dumps([clean(r) for r in rows], sort_keys=True, default=str)


def battery():
    return [
        ("song by id", queries.SONG, {"id": AMEN}),
        ("clearance summary", queries.CLEARANCE, {"id": DEMO}),
        ("clearance artists", queries.CLEARANCE_ARTISTS, {"id": DEMO, "limit": 100}),
        ("clearance gaps (song side)", queries.CLEARANCE_GAPS, {"id": DEMO}),
        ("shortest bridge", queries.BRIDGE, {"a": THINK, "b": AMEN}),
        ("ancestor paths", queries.ANCESTOR_PATHS, {"id": DEMO, "limit": 200}),
        ("sample roots", queries.ROOTS, {"id": THINK, "limit": 12}),
        ("most sampled", queries.MOST_SAMPLED, {"limit": 10}),
        ("hybrid search", queries.HYBRID_SEARCH, search.hybrid_params("the pay back", 25)),
        ("work hybrid search", queries.WORK_HYBRID, search.hybrid_params("pay back", 8)),
        ("filtered influential", queries.FILTERED_INFLUENTIAL,
         {"v": fingerprint.vector("amen brother"), "min_sampled": 10, "k": 20, "limit": 5}),
    ]


def med(fn, runs):
    times, last = [], None
    for _ in range(runs):
        started = time.perf_counter()
        last = fn()
        times.append((time.perf_counter() - started) * 1000.0)
    return statistics.median(times), last


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=str(relate.DEFAULT_DB))
    ap.add_argument("--runs", type=int, default=5)
    ap.add_argument("--min-speedup", type=float, default=5.0)
    args = ap.parse_args()
    db = Path(args.db)
    if not db.exists():
        print(f"FAIL: store not found: {db}")
        return 1

    backend = relate.open_http(db)
    rows_out, failed = [], 0
    try:
        for label, cypher, params in battery():
            # one untimed warm-up each, so plan cache and connection setup
            # are not part of the measured medians
            relate.query_cli(cypher, params=params, database=db)
            relate.query(cypher, params=params, database=db)
            cold_ms, cold_rows = med(lambda c=cypher, p=params: relate.query_cli(c, params=p, database=db),
                                     args.runs)
            warm_ms, envelope = med(lambda c=cypher, p=params: relate.query_envelope(c, params=p, database=db),
                                    args.runs)
            same = norm(envelope["rows"]) == norm(cold_rows)
            failed += 0 if same else 1
            engine_ms = envelope.get("timings", {}).get("execute_ms")
            rows_out.append((label, cold_ms, warm_ms, engine_ms, warm_ms / cold_ms if cold_ms else 0, same))

        print(f"# Rootline query backend: one-shot CLI vs native HTTP Query API")
        print(f"# {db} - {args.runs} runs per query, median wall milliseconds")
        print()
        print("| query | CLI ms | HTTP ms | engine ms | speedup | same rows |")
        print("|---|---:|---:|---:|---:|:---:|")
        for label, cold, warm, engine, ratio, same in rows_out:
            eng = f"{engine:.2f}" if engine is not None else "-"
            print(f"| {label} | {cold:.1f} | {warm:.2f} | {eng} | {1/ratio if ratio else 0:.1f}x | {'yes' if same else 'NO'} |")
        cold_all = statistics.median(r[1] for r in rows_out)
        warm_all = statistics.median(r[2] for r in rows_out)
        speedup = cold_all / warm_all if warm_all else 0.0
        print()
        print(f"median across queries: {cold_all:.1f} ms -> {warm_all:.2f} ms  ({speedup:.1f}x)")
        if failed:
            print(f"FAIL: {failed} query answer(s) differ between the two paths")
            return 1
        if speedup < args.min_speedup:
            print(f"FAIL: speedup {speedup:.1f}x is below the {args.min_speedup:.1f}x requirement")
            return 1
        print(f"PASS: every answer identical, warm path {speedup:.1f}x faster (>= {args.min_speedup:.1f}x)")
        return 0
    finally:
        relate.close_http()


if __name__ == "__main__":
    sys.exit(main())
