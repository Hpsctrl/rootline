"""Before/after benchmark: unranked CONTAINS scan vs native BM25 full-text.

Both paths run against the committed store through the Relate CLI. A hit is
the expected recording title (or artist, for artist queries) anywhere in the
first three rows. Wall time is the median of five CLI runs and includes
process start and opening the .rl file, so it is a user-visible number, not
an engine-only number.

Run:  python bench/search_scan.py
Exit code 0 only if the full-text path does not lose a single hit to the scan
and both paths return stable answers across repeats.
"""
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

# Realistic clearance-research lookups against this store. Each expected value
# is an exact title (or artist name) that exists in the store; the scan is
# expected to miss punctuation-free, reordered and misspelled forms.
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
]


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
        raise RuntimeError("search answer changed across repeated runs")
    return rows, statistics.median(walls)


def walk_plan(node, out):
    if not node:
        return
    args = node.get("args") or {}
    op = node.get("operatorType")
    if op:
        out["operators"].add(op)
    out["db_hits"] += args.get("DbHits") or 0
    out["node_reads"] += args.get("NodeReads") or 0
    if "SEARCH" in str(args.get("Details", "")):
        out["search_operators"] += 1
    for child in node.get("children") or []:
        walk_plan(child, out)


def profile(cypher, params):
    env = relate.query_envelope("PROFILE " + cypher, params=params, database=DB)
    out = {"operators": set(), "db_hits": 0, "node_reads": 0, "search_operators": 0}
    walk_plan(env.get("plan"), out)
    return out


# One title branch on its own, so the plan shows the SEARCH detail that the
# fused statement hides inside CallSubquery.
TITLE_SEARCH = """
MATCH (r:Recording)
SEARCH r IN (FULLTEXT INDEX recording_title FOR $q LIMIT $limit) SCORE AS score
RETURN r.title AS title, score ORDER BY score DESC LIMIT $limit
"""


def main():
    print(f"store: {DB}")
    print(f"hit@{TOP_K} = expected title/artist in the first {TOP_K} rows; "
          f"wall ms = median of {REPEATS} CLI runs\n")

    # The benchmark must actually exercise the index, not the scan fallback.
    _rows, mode = search.search("amen brother", TOP_K, DB)
    if mode != "fulltext":
        print(f"FAIL: full-text path unavailable (mode={mode}); store lacks the indexes")
        return 1

    scan_hits = ft_hits = 0
    scan_ms, ft_ms = [], []
    print(f"{'query':<24} {'expect':<26} {'scan':>5} {'BM25':>5} {'scan ms':>8} {'BM25 ms':>8}")
    for query, kind, expected in CASES:
        scan_rows, scan_wall = timed(
            lambda q=query: relate.query(queries.SEARCH, {"q": q, "limit": 20}, database=DB))
        ft_rows, ft_wall = timed(lambda q=query: search.search(q, 20, DB)[0])
        scan_ok = hit(scan_rows, kind, expected)
        ft_ok = hit(ft_rows, kind, expected)
        scan_hits += scan_ok
        ft_hits += ft_ok
        scan_ms.append(scan_wall)
        ft_ms.append(ft_wall)
        print(f"{query:<24} {expected:<26} {'HIT' if scan_ok else 'miss':>5} "
              f"{'HIT' if ft_ok else 'miss':>5} {scan_wall:>8.1f} {ft_wall:>8.1f}")

    total = len(CASES)
    print(f"\nhit@{TOP_K}: CONTAINS scan {scan_hits}/{total}   "
          f"BM25 full-text {ft_hits}/{total}")
    print(f"median wall per query: scan {statistics.median(scan_ms):.1f} ms   "
          f"full-text {statistics.median(ft_ms):.1f} ms")

    # Plan evidence: what the engine actually does for each path.
    scan_plan = profile(queries.SEARCH, {"q": "amen brother", "limit": 20})
    ft_plan = profile(queries.SEARCH_FULLTEXT,
                      {"q": "amen brother", "fq": "amen~1 brother~1", "limit": 20})
    title_plan = profile(TITLE_SEARCH, {"q": "amen brother", "limit": 20})
    print("\nPROFILE (query: 'amen brother')")
    print(f"  CONTAINS scan : operators={sorted(scan_plan['operators'])} "
          f"node_reads={scan_plan['node_reads']} db_hits={scan_plan['db_hits']}")
    print(f"  BM25 full-text: operators={sorted(ft_plan['operators'])} "
          f"node_reads={ft_plan['node_reads']} db_hits={ft_plan['db_hits']}")
    print(f"  title branch  : operators={sorted(title_plan['operators'])} "
          f"SEARCH operators={title_plan['search_operators']} "
          f"node_reads={title_plan['node_reads']} db_hits={title_plan['db_hits']}")

    if ft_hits < scan_hits:
        print("\nFAIL: full-text search lost hits against the scan")
        return 1
    if ft_hits < total:
        print("\nFAIL: full-text search missed a case it is expected to answer")
        return 1
    print("\nSEARCH BENCH PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
