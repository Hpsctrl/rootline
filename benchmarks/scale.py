"""Scale stress test: 1x, 5x and 10x the committed graph, measured end to end.

For each scale the graph is replicated as disjoint components (so a per-copy
answer must not change), rebuilt into a real Relate store, then measured:

  ingest      build wall/engine seconds and on-disk store bytes
  query       p50/p95 engine ms and CLI wall ms for multi-hop statements
  cold start  fresh-process open time: `relate info` (metadata only) vs the
              first query (Relate loads the whole graph into memory on open)
  memory      the engine's own logical graph size vs the OS peak working set
              of the query process (Relate holds the whole graph in RAM)

Run standalone:  python benchmarks/scale.py [--quick]
"""
import argparse
import json
import shutil
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from benchmarks import common  # noqa: E402
from rootline import build as builder  # noqa: E402

ANCHOR = "bccaafb3-83a7-406e-aaf7-a03408122e3c"

# Each statement is 3+ hops. The first three aggregate over the whole graph, so
# their cost grows with store size; the last is anchored, so it is a control
# that should stay flat. Answers are asserted against the 1x store.
QUERIES = [
    ("global 4-hop sample closure",
     "MATCH (r:Recording)-[:SAMPLES*1..4]->(s:Recording) RETURN count(DISTINCT s) AS v",
     "linear"),
    ("global 6-hop sample closure",
     "MATCH (r:Recording)-[:SAMPLES*1..6]->(s:Recording) RETURN count(DISTINCT s) AS v",
     "linear"),
    ("global 4-hop to artists",
     "MATCH (r:Recording)-[:SAMPLES*1..4]->(s:Recording)-[:BY]->(a:Artist) "
     "RETURN count(DISTINCT a) AS v",
     "linear"),
    # Every copy's ids carry a ~k suffix, so copy 0 is ANCHOR~0.
    ("anchored 8-hop clearance",
     f"MATCH (r:Recording {{id:'{ANCHOR}~0'}})-[:SAMPLES*1..8]->(s:Recording) "
     "RETURN count(DISTINCT s) AS v",
     "constant"),
]

COUNT = "MATCH (n) RETURN count(n) AS v"


def one_answer(cypher, database):
    rows, _, _ = common.query(cypher, database=database)
    return rows[0]["v"] if rows else None


def scale_run(scale, seed, repeats, workdir, base_answers):
    workdir.mkdir(parents=True, exist_ok=True)
    seed_path = workdir / f"seed_{scale}x.json"
    store_path = workdir / f"rootline_{scale}x.rl"
    scaled = common.scaled_seed(seed, scale)
    seed_path.write_text(json.dumps(scaled), encoding="utf-8")

    started = time.perf_counter()
    info = builder.build(seed_path, store_path)
    ingest_wall = time.perf_counter() - started

    nodes = sum(row["n"] for row in info["nodes"])
    rels = sum(row["n"] for row in info["relationships"])

    query_rows = []
    for name, cypher, kind in QUERIES:
        answer, engine, wall = common.timed_query(cypher, database=store_path,
                                                 repeats=repeats)
        value = answer[0]["v"] if answer else None
        expected = base_answers.get(name)
        if expected is None:
            # 1x is the reference: record its answer instead of asserting it.
            expected, correct = value, True
        else:
            if kind == "linear":
                expected = expected * scale
            correct = value == expected
        query_rows.append({
            "name": name,
            "kind": kind,
            "value": value,
            "expected": expected,
            "correct": correct,
            "engine_ms": common.summarize(engine),
            "wall_ms": common.summarize(wall),
        })

    # Cold start: every CLI call is a fresh process, so this is the real
    # open-the-file-from-disk cost. `relate info` reads metadata only;
    # COUNT opens the graph and runs one trivial statement.
    info_wall = common.cli_info_wall(store_path, repeats=repeats)
    count_rows, count_engine, count_wall = common.timed_query(
        COUNT, database=store_path, repeats=repeats)
    count_value = count_rows[0]["v"] if count_rows else None

    # Memory: Relate holds the whole graph in RAM, so the process peak is the
    # real footprint. `logical_bytes` is the engine's own tally; `peak_query`
    # is the OS peak working set of the same trivial COUNT process.
    logical_bytes = common.logical_graph_bytes(store_path, workdir / f"probe_{scale}x.rl")
    peak_query = common.peak_query_mb(COUNT, database=store_path)
    peak_info = common.peak_info_mb(store_path)

    return {
        "scale": scale,
        "seed_bytes": seed_path.stat().st_size,
        "store_bytes": common.store_bytes(store_path),
        "nodes": nodes,
        "relationships": rels,
        "ingest_engine_s": info["seconds"],
        "ingest_wall_s": round(ingest_wall, 2),
        "queries": query_rows,
        "cold_start": {
            "info_wall_ms": common.summarize(info_wall),
            "first_query_wall_ms": common.summarize(count_wall),
            "first_query_engine_ms": common.summarize(count_engine),
            "count": count_value,
        },
        "memory": {
            "logical_bytes": logical_bytes,
            "peak_query_mb": peak_query,
            "peak_info_mb": peak_info,
            # The whole graph has to fit in the query process.
            "graph_fits": peak_query["p50"] * 1e6 >= logical_bytes,
        },
    }


def run(scales=(1, 5, 10), repeats=7, keep=False):
    seed = common.load_seed()
    workdir = common.WORK / f"scale_{int(time.time())}"
    base_answers = {}
    results = []
    try:
        for i, scale in enumerate(scales):
            result = scale_run(scale, seed, repeats, workdir, base_answers)
            if i == 0:
                base_answers = {q["name"]: q["value"] for q in result["queries"]}
            results.append(result)
    finally:
        if not keep:
            shutil.rmtree(workdir, ignore_errors=True)
    return results


def report(results):
    print("## Scale stress (real stores rebuilt from replicated seeds)\n")
    print("| scale | nodes | relationships | ingest wall s | ingest engine s | store bytes |")
    print("|---:|---:|---:|---:|---:|---:|")
    for r in results:
        print(f"| {r['scale']}x | {r['nodes']:,} | {r['relationships']:,} "
              f"| {r['ingest_wall_s']:.1f} | {r['ingest_engine_s']:.1f} "
              f"| {r['store_bytes']:,} |")

    print("\n| scale | query | answer | correct | engine p50 ms | engine p95 ms | wall p50 ms |")
    print("|---:|---|---:|:---:|---:|---:|---:|")
    for r in results:
        for q in r["queries"]:
            print(f"| {r['scale']}x | {q['name']} | {q['value']} | {q['correct']} "
                  f"| {q['engine_ms']['p50']} | {q['engine_ms']['p95']} | {q['wall_ms']['p50']} |")

    print("\n| scale | relate info wall p50 ms | first query wall p50 ms | first query engine p50 ms | nodes counted |")
    print("|---:|---:|---:|---:|---:|")
    for r in results:
        cs = r["cold_start"]
        print(f"| {r['scale']}x | {cs['info_wall_ms']['p50']} | {cs['first_query_wall_ms']['p50']} "
              f"| {cs['first_query_engine_ms']['p50']} | {cs['count']:,} |")

    print("\n### Memory: the whole graph lives in RAM\n")
    print("| scale | nodes | disk bytes | logical bytes | disk / logical | peak query MB | peak info MB | peak / logical |")
    print("|---:|---:|---:|---:|---:|---:|---:|---:|")
    for r in results:
        m = r["memory"]
        disk = r["store_bytes"]
        logical = m["logical_bytes"]
        print(f"| {r['scale']}x | {r['nodes']:,} | {disk:,} | {logical:,} "
              f"| {disk / logical:.2f} | {m['peak_query_mb']['p50']:.1f} "
              f"| {m['peak_info_mb']['p50']:.1f} | {m['peak_query_mb']['p50'] * 1e6 / logical:.2f} |")
    print()


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--quick", action="store_true", help="1x and 5x only, fewer repeats")
    ap.add_argument("--keep", action="store_true", help="keep generated seeds and stores")
    args = ap.parse_args()
    scales = (1, 5) if args.quick else (1, 5, 10)
    res = run(scales=scales, repeats=5 if args.quick else 7, keep=args.keep)
    report(res)
    ok = (all(q["correct"] for r in res for q in r["queries"])
          and all(r["memory"]["graph_fits"] for r in res))
    sys.exit(0 if ok else 1)
