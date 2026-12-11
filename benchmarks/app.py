"""App-level quality battery: the README's headline claims, gated in the suite.

The other suite sections measure the engine (graph vs flat, scale, warm
transport). This one measures the product's own answers on the committed
store, with the before/after comparator each claim was made against:

  recording search   CONTAINS scan vs native BM25 vs native hybrid, hit@3
  Work search        BM25-only vs hybrid over the song (Work) layer, hit@3
  filtered search    unfiltered vector vs filtered vector, hit@1
  dossier            seven aggregate statements vs one subquery statement,
                     identical values and median wall time
  ghost              the dossier's unknown-source count named as a queue,
                     partition asserted exact on three anchors

Every case list and the legacy dossier statements are imported from the
standalone `bench/*.py` scripts, so the suite and the single-topic benches can
never drift apart. One CLI run per case per mode: hit rates are deterministic,
and the median wall per query is taken across the battery (n = 10-13).

Run standalone:  python benchmarks/app.py [--quick]
Exit code 0 only if every headline claim still holds.
"""
import argparse
import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from benchmarks import common  # noqa: E402
from bench.dossier import LEGACY  # noqa: E402
from bench.filtered_search import INFLUENTIAL, hit1, hit3, unfiltered_vector  # noqa: E402
from bench.ghost import ANCHORS as GHOST_ANCHORS  # noqa: E402
from bench.search_scan import CASES as RECORDING_CASES  # noqa: E402
from bench.work_search import CASES as WORK_CASES, HARD as WORK_HARD  # noqa: E402
from rootline import dossier, ghost, queries, relate, search  # noqa: E402

DB = common.STORE
TOP_K = 3
DOSSIER_ANCHORS = GHOST_ANCHORS[:2]   # Blow My Speakers Up, This Is the Remix


def timed(fn):
    """Run fn once; return (result, wall ms)."""
    started = time.perf_counter()
    result = fn()
    return result, (time.perf_counter() - started) * 1000


def row_hit(rows, field, expected, k=TOP_K):
    want = expected.lower()
    return any((row.get(field) or "").lower() == want for row in rows[:k])


def recording_search():
    """CONTAINS scan vs BM25 vs hybrid on the same 13 recording lookups."""
    scan_hits = bm_hits = hy_hits = 0
    scan_ms, bm_ms, hy_ms = [], [], []
    misses = []
    for query, kind, expected in RECORDING_CASES:
        scan_rows, scan_wall = timed(
            lambda q=query: relate.query(queries.SEARCH, {"q": q, "limit": 20}, database=DB))
        bm_rows, bm_wall = timed(lambda q=query: search.search(q, 20, DB)[0])
        hy_rows, hy_wall = timed(lambda q=query: search.hybrid(q, 20, DB)[0])
        scan_ok = row_hit(scan_rows, kind, expected)
        bm_ok = row_hit(bm_rows, kind, expected)
        hy_ok = row_hit(hy_rows, kind, expected)
        scan_hits += scan_ok
        bm_hits += bm_ok
        hy_hits += hy_ok
        scan_ms.append(scan_wall)
        bm_ms.append(bm_wall)
        hy_ms.append(hy_wall)
        if not hy_ok:
            misses.append(query)
    return {"cases": len(RECORDING_CASES), "scan_hits": scan_hits,
            "bm25_hits": bm_hits, "hybrid_hits": hy_hits,
            "scan_ms": round(statistics.median(scan_ms), 1),
            "bm25_ms": round(statistics.median(bm_ms), 1),
            "hybrid_ms": round(statistics.median(hy_ms), 1),
            "hybrid_misses": misses}


def work_search():
    """BM25-only vs hybrid over the underlying songs; hard cases must flip."""
    bm_hits = hy_hits = 0
    bm_ms, hy_ms = [], []
    hard = {}
    for query, expected in WORK_CASES:
        bm_rows, bm_wall = timed(lambda q=query: search.work_search(q, 20, DB, bm25=True)[0])
        hy_rows, hy_wall = timed(lambda q=query: search.work_search(q, 20, DB)[0])
        bm_ok = row_hit(bm_rows, "title", expected)
        hy_ok = row_hit(hy_rows, "title", expected)
        bm_hits += bm_ok
        hy_hits += hy_ok
        bm_ms.append(bm_wall)
        hy_ms.append(hy_wall)
        if (query, expected) in WORK_HARD:
            hard[query] = {"bm25": bm_ok, "hybrid": hy_ok}
    return {"cases": len(WORK_CASES), "bm25_hits": bm_hits, "hybrid_hits": hy_hits,
            "bm25_ms": round(statistics.median(bm_ms), 1),
            "hybrid_ms": round(statistics.median(hy_ms), 1),
            "hard": hard}


def filtered_search():
    """Unfiltered native vector vs filtered native vector, influential targets."""
    uf1 = f1 = uf3 = f3 = 0
    uf_ms, f_ms = [], []
    for query, expected in INFLUENTIAL:
        u_rows, u_wall = timed(lambda q=query: unfiltered_vector(q))
        f_rows, f_wall = timed(lambda q=query: search.influential(q, 5, 10, DB)[0])
        uf1 += hit1(u_rows, expected)
        f1 += hit1(f_rows, expected)
        uf3 += hit3(u_rows, expected)
        f3 += hit3(f_rows, expected)
        uf_ms.append(u_wall)
        f_ms.append(f_wall)
    return {"cases": len(INFLUENTIAL), "unfiltered_hit1": uf1, "filtered_hit1": f1,
            "unfiltered_hit3": uf3, "filtered_hit3": f3,
            "unfiltered_ms": round(statistics.median(uf_ms), 1),
            "filtered_ms": round(statistics.median(f_ms), 1)}


def dossier_battery(repeats=2):
    """Seven statements vs one statement: identical values, measured wall."""
    anchors = []
    for rid in DOSSIER_ANCHORS:
        legacy_walls, dossier_walls = [], []
        values = None
        got = None
        for _ in range(repeats):
            legacy_started = time.perf_counter()
            values = {}
            for name, cypher in LEGACY:
                env = relate.query_envelope_cli(cypher, {"id": rid}, DB)
                row = env["rows"][0] if env.get("rows") else {}
                values[name] = row.get("v") or 0
            legacy_walls.append((time.perf_counter() - legacy_started) * 1000)
            env, wall = timed(
                lambda: relate.query_envelope(queries.DOSSIER, {"id": rid}, DB))
            row = env["rows"][0] if env.get("rows") else {}
            got = {"sources": row.get("sources"), "artists": row.get("artists"),
                   "songs": row.get("songs"), "roots": row.get("roots"),
                   "descendants": row.get("descendants"),
                   "unknown_sources": row.get("unknown_sources"),
                   "deepest": row.get("deepest") or 0}
            dossier_walls.append(wall)
        anchors.append({
            "title": dossier.dossier(rid, DB).get("title") or rid,
            "legacy_ms": round(statistics.median(legacy_walls)),
            "dossier_ms": round(statistics.median(dossier_walls)),
            "equal": values == got,
            "values": got,
        })
    legacy = statistics.median(a["legacy_ms"] for a in anchors)
    one = statistics.median(a["dossier_ms"] for a in anchors)
    return {"anchors": anchors, "statements": [len(LEGACY), 1],
            "median_legacy_ms": round(legacy), "median_dossier_ms": round(one),
            "speedup": round(legacy / one, 1) if one else None}


def ghost_battery():
    """The dossier's unknowns, named: partition exact on every anchor."""
    anchors = []
    named = 0
    walls = []
    for rid in GHOST_ANCHORS:
        row = dossier.dossier(rid, DB)
        result, wall = timed(lambda: ghost.ghosts(rid, DB))
        walls.append(wall)
        total = (result["both"] + result["artist_only"]
                 + result["song_only"] + result["neither"])
        anchors.append({
            "title": row.get("title") or rid,
            "sources": result["sources"],
            "ghosts": result["neither"],
            "dossier_unknowns": row.get("unknown_sources"),
            "partition_exact": total == row.get("sources"),
            "named": len(result["ghosts"]),
        })
        named += len(result["ghosts"])
    return {"anchors": anchors, "named": named,
            "median_ms": round(statistics.median(walls))}


def run(quick=False):
    return {
        "recording_search": recording_search(),
        "work_search": work_search(),
        "filtered_search": filtered_search(),
        "dossier": dossier_battery(repeats=1 if quick else 2),
        "ghost": ghost_battery(),
    }


def ok(result):
    rec = result["recording_search"]
    work = result["work_search"]
    filt = result["filtered_search"]
    dos = result["dossier"]
    gh = result["ghost"]
    checks = [
        rec["hybrid_hits"] >= rec["bm25_hits"] and rec["hybrid_hits"] == rec["cases"],
        work["hybrid_hits"] >= work["bm25_hits"] and work["hybrid_hits"] == work["cases"],
        all(h["bm25"] is False and h["hybrid"] is True for h in work["hard"].values()),
        filt["filtered_hit1"] == filt["cases"] and filt["filtered_hit1"] > filt["unfiltered_hit1"],
        all(a["equal"] for a in dos["anchors"]) and (dos["speedup"] or 0) >= 3,
        all(a["partition_exact"] and a["named"] == a["ghosts"] for a in gh["anchors"])
        and gh["named"] > 0,
    ]
    return all(checks)


def report(result):
    rec = result["recording_search"]
    work = result["work_search"]
    filt = result["filtered_search"]
    dos = result["dossier"]
    gh = result["ghost"]

    print("## App battery: the headline claims, gated\n")
    print("| battery | before | after | median wall ms |")
    print("|---|---|---|---:|")
    print(f"| recording search hit@{TOP_K} | CONTAINS scan {rec['scan_hits']}/{rec['cases']} "
          f"| BM25 {rec['bm25_hits']}/{rec['cases']}, hybrid {rec['hybrid_hits']}/{rec['cases']} "
          f"| scan {rec['scan_ms']}, BM25 {rec['bm25_ms']}, hybrid {rec['hybrid_ms']} |")
    print(f"| Work search hit@{TOP_K} | BM25-only {work['bm25_hits']}/{work['cases']} "
          f"| hybrid {work['hybrid_hits']}/{work['cases']} "
          f"| BM25 {work['bm25_ms']}, hybrid {work['hybrid_ms']} |")
    print(f"| filtered search hit@1 | unfiltered {filt['unfiltered_hit1']}/{filt['cases']} "
          f"| filtered {filt['filtered_hit1']}/{filt['cases']} "
          f"| unfiltered {filt['unfiltered_ms']}, filtered {filt['filtered_ms']} |")
    print(f"| dossier ({dos['statements'][0]} stmts -> {dos['statements'][1]}) "
          f"| {dos['median_legacy_ms']} ms | {dos['median_dossier_ms']} ms "
          f"({dos['speedup']}x) | values equal on {sum(a['equal'] for a in dos['anchors'])}/"
          f"{len(dos['anchors'])} anchors |")
    print(f"| ghost explainer | count only | {gh['named']} ghosts named "
          f"| {gh['median_ms']} ms per anchor |")

    print("\nHard Work cases (BM25 miss, hybrid hit):")
    for query, flags in work["hard"].items():
        print(f"  {query:<16} BM25={'HIT' if flags['bm25'] else 'miss'}  "
              f"hybrid={'HIT' if flags['hybrid'] else 'miss'}")

    print("\nDossier anchors:")
    for anchor in dos["anchors"]:
        print(f"  {anchor['title'][:40]:<42} {anchor['legacy_ms']:>5} ms -> "
              f"{anchor['dossier_ms']:>4} ms  equal={anchor['equal']}")

    print("\nGhost anchors:")
    for anchor in gh["anchors"]:
        print(f"  {anchor['title'][:40]:<42} sources {anchor['sources']:>3}  "
              f"ghosts {anchor['ghosts']:>2} (dossier unknowns "
              f"{anchor['dossier_unknowns']})  named {anchor['named']:>2}  "
              f"partition exact={anchor['partition_exact']}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--quick", action="store_true")
    args = ap.parse_args()
    result = run(quick=args.quick)
    report(result)
    passed = ok(result)
    print("\nAPP BATTERY PASSED" if passed else "\nAPP BATTERY FAILED")
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
