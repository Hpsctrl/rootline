"""Measured before/after: BM25-only vs native hybrid search over the song (Work) layer.

A Recording is one performance; the Work is the underlying song all its covers
share. Before this path existed, a Work could only be reached by an id - a
search for a song name returned recordings but never the family of versions.
Both paths here query the committed Relate store through the same CLI wrapper.
`hit@3` is the expected Work title in the first three rows. The hard cases are a
split compound word and two typos that BM25 alone cannot rank; the Work vector
branch rescues them. Wall time is the median of five runs and includes process
start and opening the .rl file. Every number is measured here, not hard-coded.

Run:  python bench/work_search.py
Exit 0 only if hybrid never loses a hit, answers every hard case, and the
PROFILE shows the native vector index.
"""
import json
import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from rootline import queries, relate, search  # noqa: E402

DB = ROOT / "store" / "rootline.rl"
REPEATS = 5
TOP_K = 3

# Real song-title lookups against this store, plus hard forms.
CASES = [
    ("hallelujah", "Hallelujah"),
    ("the payback", "The Payback"),
    ("shake it off", "Shake It Off"),
    ("party rock anthem", "Party Rock Anthem"),
    ("amen brother", "Amen, Brother"),
    ("think about it", "Think (About It)"),
    ("funky drummer", "Funky Drummer"),
    ("yesterday", "Yesterday"),
    ("wonderwall", "Wonderwall"),
    # Hard cases: split compound word and two typos.
    ("pay back", "The Payback"),
    ("halleluja", "Hallelujah"),
    ("wonderwal", "Wonderwall"),
]
HARD = CASES[-3:]


def hit(rows, expected):
    want = expected.lower()
    return any((row.get("title") or "").lower() == want for row in rows[:TOP_K])


def timed(fn):
    walls, values = [], []
    for _ in range(REPEATS):
        started = time.perf_counter()
        rows = fn()
        walls.append((time.perf_counter() - started) * 1000)
        values.append(tuple((r.get("id"), r.get("title")) for r in rows))
    if len(set(values)) != 1:
        raise RuntimeError("Work search answer changed across repeated runs")
    return rows, statistics.median(walls)


def walk_plan(node, out):
    if not node:
        return
    args = node.get("args") or {}
    op = node.get("operatorType")
    if op:
        out["operators"].add(op)
    if "VectorScanMatrix" in args:
        out["vector_scans"] += args["VectorScanMatrix"]
    out["db_hits"] += args.get("DbHits") or 0
    for child in node.get("children") or []:
        walk_plan(child, out)


def main():
    print(f"store: {DB}")
    print(f"hit@{TOP_K} = expected song title in the first {TOP_K} rows; "
          f"wall ms = median of {REPEATS} CLI runs\n")

    indexes = json.dumps(relate.query("SHOW INDEXES", database=DB))
    for name in ("work_title", "work_vec"):
        if name not in indexes:
            print(f"FAIL: index {name} missing; rebuild with python -m rootline.build")
            return 1

    bm_hits = hy_hits = 0
    bm_ms, hy_ms, hard = [], [], {}
    print(f"{'query':<24} {'expect':<22} {'BM25':>5} {'HYBRID':>7} {'BM25 ms':>8} {'HY ms':>8}")
    for query, expected in CASES:
        bm_rows, bm_wall = timed(lambda q=query: search.work_search(q, 20, DB, bm25=True)[0])
        hy_rows, hy_wall = timed(lambda q=query: search.work_search(q, 20, DB)[0])
        bm_ok, hy_ok = hit(bm_rows, expected), hit(hy_rows, expected)
        bm_hits += bm_ok
        hy_hits += hy_ok
        bm_ms.append(bm_wall)
        hy_ms.append(hy_wall)
        if (query, expected) in HARD:
            hard[query] = (bm_ok, hy_ok, [r.get("title") for r in hy_rows[:TOP_K]])
        print(f"{query:<24} {expected:<22} {'HIT' if bm_ok else '---':>5} "
              f"{'HIT' if hy_ok else '---':>7} {bm_wall:>8.1f} {hy_wall:>8.1f}")

    total = len(CASES)
    print(f"\nhit@{TOP_K}: BM25-only {bm_hits}/{total}   native hybrid {hy_hits}/{total}")
    print(f"median wall per query: BM25 {statistics.median(bm_ms):.1f} ms   "
          f"hybrid {statistics.median(hy_ms):.1f} ms")
    print("\nHard cases BM25 misses but the vector branch rescues:")
    for query, (bm_ok, hy_ok, rows) in hard.items():
        print(f"  {query:<20} BM25={'HIT' if bm_ok else 'miss'} "
              f"hybrid={'HIT' if hy_ok else 'miss'}  -> {rows[:2]}")

    # Engine plan evidence: the Work hybrid statement must scan the native
    # vector index, not rank in Python.
    params = search.hybrid_params("hallelujah", 5)
    env = relate.query_envelope("PROFILE " + queries.WORK_HYBRID, params=params, database=DB)
    plan = {"operators": set(), "vector_scans": 0, "db_hits": 0}
    walk_plan(env.get("plan"), plan)
    print("\nPROFILE (Work hybrid query 'hallelujah')")
    print(f"  operators={sorted(plan['operators'])}")
    print(f"  vector scans={plan['vector_scans']}  db_hits={plan['db_hits']}")

    if hy_hits < bm_hits:
        print("\nFAIL: hybrid Work search lost hits against BM25-only")
        return 1
    if hy_hits != total:
        print("\nFAIL: hybrid Work search missed a case it is expected to answer")
        return 1
    if any(bm_ok or not hy_ok for bm_ok, hy_ok, _ in hard.values()):
        print("\nFAIL: a hard case was not a real BM25 miss / hybrid hit")
        return 1
    if plan["vector_scans"] < 1:
        print("\nFAIL: PROFILE shows no native vector index scan for Work search")
        return 1
    print("\nWORK SEARCH BENCH PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
