"""Measured before/after: BM25-only vs native hybrid search (vectors + BM25).

Both paths query the committed Relate store through the same CLI wrapper.
`hit@3` is the expected title (or artist, for artist queries) in the first
three rows. The three hard cases are two-edit typos / a split compound word
that BM25's one-edit fuzzy branch cannot rank; the vector branch rescues them.
Wall time is the median of five runs and includes process start and opening
the .rl file. Every number is measured here, not hard-coded.

Run:  python bench/hybrid_search.py
Exit 0 only if hybrid never loses a hit, answers every hard case, and is
stable across repeats.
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

# 13 lookups BM25 already answers + 3 hard forms it cannot rank.
CASES = [
    ("amen brother", "title", "Amen, Brother"),
    ("think about it", "title", "Think (About It)"),
    ("funky drummer part 1", "title", "Funky Drummer, Part 1"),
    ("funky drumer", "title", "Funky Drummer"),
    ("think abuot it", "title", "Think (About It)"),
    ("brother amen", "title", "Amen, Brother"),
    ("uptown funk", "title", "Uptown Funk"),
    ("tik tok", "title", "TiK ToK"),
    ("hallelujah", "title", "Hallelujah"),
    ("more spell on you", "title", "More Spell on You"),
    ("straight outta compton", "title", "Straight Outta Compton"),
    ("winstons", "artist", "The Winstons"),
    ("james brown", "artist", "James Brown"),
    # Hard cases: two-edit typo, missing letter, split compound word.
    ("the pay back", "title", "The Payback"),
    ("hallejah", "title", "Hallelujah"),
    ("hale lujah", "title", "Hallelujah"),
]
HARD = CASES[-3:]


def hit(rows, kind, expected):
    field = "title" if kind == "title" else "artist"
    want = expected.lower()
    return any((row.get(field) or "").lower() == want for row in rows[:TOP_K])


def timed(fn):
    walls, values = [], []
    for _ in range(REPEATS):
        started = time.perf_counter()
        rows = fn()
        walls.append((time.perf_counter() - started) * 1000)
        values.append(tuple((r.get("id"), r.get("title")) for r in rows))
    if len(set(values)) != 1:
        raise RuntimeError("hybrid answer changed across repeated runs")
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
    if "SEARCH" in str(args.get("Details", "")):
        out["search_operators"] += 1
    out["db_hits"] += args.get("DbHits") or 0
    for child in node.get("children") or []:
        walk_plan(child, out)


def main():
    print(f"store: {DB}")
    print(f"hit@{TOP_K} = expected title/artist in the first {TOP_K} rows; "
          f"wall ms = median of {REPEATS} CLI runs\n")

    indexes = json.dumps(relate.query("SHOW INDEXES", database=DB))
    for name in ("recording_vec", "artist_vec", "recording_title", "artist_name"):
        if name not in indexes:
            print(f"FAIL: index {name} missing; rebuild with python -m rootline.build")
            return 1

    ft_hits = hy_hits = 0
    ft_ms, hy_ms, hard = [], [], {}
    print(f"{'query':<26} {'expect':<24} {'BM25':>5} {'HYBRID':>7} {'BM25 ms':>8} {'HY ms':>8}")
    for query, kind, expected in CASES:
        ft_rows, ft_wall = timed(lambda q=query: search.search(q, 20, DB)[0])
        hy_rows, hy_wall = timed(lambda q=query: search.hybrid(q, 20, DB)[0])
        ft_ok, hy_ok = hit(ft_rows, kind, expected), hit(hy_rows, kind, expected)
        ft_hits += ft_ok
        hy_hits += hy_ok
        ft_ms.append(ft_wall)
        hy_ms.append(hy_wall)
        if (query, kind, expected) in HARD:
            hard[query] = (ft_ok, hy_ok, [r.get(kind) for r in hy_rows[:TOP_K]])
        print(f"{query:<26} {expected:<24} {'HIT' if ft_ok else '---':>5} "
              f"{'HIT' if hy_ok else '---':>7} {ft_wall:>8.1f} {hy_wall:>8.1f}")

    total = len(CASES)
    print(f"\nhit@{TOP_K}: BM25-only {ft_hits}/{total}   native hybrid {hy_hits}/{total}")
    print(f"median wall per query: BM25 {statistics.median(ft_ms):.1f} ms   "
          f"hybrid {statistics.median(hy_ms):.1f} ms")
    print("\nHard cases BM25 misses but the vector branch rescues:")
    for query, (ft_ok, hy_ok, rows) in hard.items():
        print(f"  {query:<20} BM25={'HIT' if ft_ok else 'miss'} "
              f"hybrid={'HIT' if hy_ok else 'miss'}  -> {rows[:2]}")

    # Engine plan evidence: the hybrid statement must actually use the native
    # vector index, not a Python-side similarity computation.
    params = search.hybrid_params("blow my speakers up", 5)
    env = relate.query_envelope("PROFILE " + queries.HYBRID_SEARCH, params=params, database=DB)
    plan = {"operators": set(), "vector_scans": 0, "search_operators": 0, "db_hits": 0}
    walk_plan(env.get("plan"), plan)
    print("\nPROFILE (hybrid query 'blow my speakers up')")
    print(f"  operators={sorted(plan['operators'])}")
    print(f"  vector scans={plan['vector_scans']}  SEARCH operators={plan['search_operators']}  "
          f"db_hits={plan['db_hits']}")

    if hy_hits < ft_hits:
        print("\nFAIL: hybrid lost hits against BM25-only")
        return 1
    if hy_hits != total:
        print("\nFAIL: hybrid missed a case it is expected to answer")
        return 1
    if any(ft_ok or not hy_ok for ft_ok, hy_ok, _ in hard.values()):
        print("\nFAIL: a hard case was not a real BM25 miss / hybrid hit")
        return 1
    if plan["vector_scans"] < 1:
        print("\nFAIL: PROFILE shows no native vector index scan")
        return 1
    print("\nHYBRID BENCH PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
