"""Measured before/after for two deep Relate capabilities (Turn 8).

A. Filtered native vector search. The `recording_vec_infl` index declares
   WITH [r.sampled_count, r.has_work, r.credited]; WHERE inside SEARCH
   filters before ranking/LIMIT, so only influential originals compete.
   Battery: ten lookups whose targets are sampled 10+ times. Comparator:
   the same fingerprint through the unfiltered `recording_vec` index.
   Controls: two lookups whose targets are NOT influential - the filter
   must miss them (it bites) while unfiltered still hits.

B. Accent-folding full-text indexes. The three BM25 indexes are created
   with `fulltext.analyzer: 'standard-folding'`, so ASCII queries match
   accented titles/artists. Comparator: the old CONTAINS scan on the same
   store. Battery: queries typed without diacritics.

Every number is measured here against the committed store; wall ms is the
median of five runs including process start and store open.
Run:  python bench/filtered_search.py   (exit 0 only if all assertions hold)
"""
import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from rootline import fingerprint, queries, relate, search  # noqa: E402

DB = ROOT / "store" / "rootline.rl"
REPEATS = 5

# Targets are all sampled >= 10 times (Think 91, Amen Brother 50,
# Funky Drummer Part 1 21, Harder Better Faster Stronger 18, It's a New Day 15).
INFLUENTIAL = [
    ("amen brother", "Amen, Brother"),
    ("amne brother", "Amen, Brother"),
    ("amen bortherr", "Amen, Brother"),
    ("think about it", "Think (About It)"),
    ("think abuot it", "Think (About It)"),
    ("thnk about it", "Think (About It)"),
    ("funky drummer", "Funky Drummer, Part 1"),
    ("harder better faster stronger", "Harder, Better, Faster, Stronger"),
    ("harder beter faster stronger", "Harder, Better, Faster, Stronger"),
    ("its a new day", "It\u2019s a New Day"),
]
# Targets are NOT influential: filtered search must miss, unfiltered hit@3.
CONTROLS = [
    ("blw my speakers up", "Blow My Speakers Up"),
    ("uptown funk", "Uptown Funk"),
]
# (query, field, expected substring) typed without diacritics.
ACCENTED = [
    ("jurgens", "artist", "J\u00fcrgens"),
    ("celeste", "artist", "C\u00e9leste"),
    ("beyonce", "artist", "Beyonc\u00e9"),
    ("senales", "title", "Se\u00f1ales"),
]
ASCII_CONTROLS = [
    ("winstons", "artist", "The Winstons"),
    ("amen brother", "title", "Amen, Brother"),
]

UNFILTERED_VECTOR = """
MATCH (r:Recording)
SEARCH r IN (VECTOR INDEX recording_vec FOR $v LIMIT $k) SCORE AS score
RETURN r.title AS title ORDER BY score DESC, title LIMIT $limit
"""


def timed(fn):
    walls, values = [], []
    for _ in range(REPEATS):
        started = time.perf_counter()
        rows = fn()
        walls.append((time.perf_counter() - started) * 1000)
        values.append(tuple(r.get("title") or r.get("artist") for r in rows))
    if len(set(values)) != 1:
        raise RuntimeError("answer changed across repeated runs")
    return rows, statistics.median(walls)


def hit1(rows, expected):
    return bool(rows) and (rows[0].get("title") or "").lower() == expected.lower()


def hit3(rows, expected):
    return any((r.get("title") or "").lower() == expected.lower() for r in rows[:3])


def unfiltered_vector(q, limit=5):
    return relate.query(UNFILTERED_VECTOR,
                        params={"v": fingerprint.vector(q), "k": max(20, limit), "limit": limit},
                        database=DB)


def main():
    print(f"store: {DB}\n")
    failures = []

    print("== A. filtered vector search: influential originals only ==")
    total = relate.query("MATCH (r:Recording) RETURN count(r) AS n", database=DB)[0]["n"]
    pool10 = relate.query(queries.INFLUENTIAL_POOL, params={"min_sampled": 10}, database=DB)[0]["n"]
    pool3 = relate.query(queries.INFLUENTIAL_POOL, params={"min_sampled": 3}, database=DB)[0]["n"]
    print(f"recordings: {total}; sampled>=10: {pool10}; sampled>=3: {pool3}\n")

    uf1 = f1 = uf3 = f3 = 0
    uf_ms, f_ms = [], []
    print(f"{'query':<32} {'expect':<38} {'unfilt top1':<38} {'unf@1':>5} {'filt@1':>6}")
    for query, expected in INFLUENTIAL:
        urows, uwall = timed(lambda q=query: unfiltered_vector(q))
        frows, fwall = timed(lambda q=query: search.influential(q, 5, 10, DB)[0])
        uf1 += hit1(urows, expected); f1 += hit1(frows, expected)
        uf3 += hit3(urows, expected); f3 += hit3(frows, expected)
        uf_ms.append(uwall); f_ms.append(fwall)
        print(f"{query:<32} {expected:<38} {(urows[0]['title'] if urows else '-'):<38} "
              f"{'HIT' if hit1(urows, expected) else 'miss':>5} {'HIT' if hit1(frows, expected) else 'miss':>6}")
    print(f"\nhit@1: unfiltered {uf1}/{len(INFLUENTIAL)}  filtered {f1}/{len(INFLUENTIAL)}"
          f"   hit@3: unfiltered {uf3}/{len(INFLUENTIAL)}  filtered {f3}/{len(INFLUENTIAL)}")
    print(f"median wall ms: unfiltered {statistics.median(uf_ms):.1f}  filtered {statistics.median(f_ms):.1f}")
    if f1 != len(INFLUENTIAL):
        failures.append("filtered search missed an influential target at hit@1")
    if f1 <= uf1:
        failures.append("filtered search did not beat unfiltered at hit@1")

    print("\ncontrols (targets are not influential; the filter must bite):")
    for query, expected in CONTROLS:
        urows = unfiltered_vector(query)
        frows = search.influential(query, 5, 10, DB)[0]
        print(f"  {query:<24} unfiltered hit@3={hit3(urows, expected)}  filtered hit@3={hit3(frows, expected)}")
        if hit3(frows, expected) or not hit3(urows, expected):
            failures.append(f"control {query!r} did not behave as measured")

    params = {"v": fingerprint.vector("amen brother"), "min_sampled": 10, "k": 20, "limit": 5}
    env = relate.query_envelope("PROFILE " + queries.FILTERED_INFLUENTIAL, params=params, database=DB)
    import json
    if "VectorScanMatrix" in json.dumps(env.get("plan")):
        print("PROFILE: VectorScanMatrix present (native filtered vector scan)")
    else:
        failures.append("PROFILE shows no VectorScanMatrix for filtered search")

    print("\n== B. accent-folding full-text ==")
    for query, field, expected in ACCENTED + ASCII_CONTROLS:
        folded = search.search(query, 5, DB)[0]
        folded_ok = any(expected.lower() in (r.get(field) or "").lower() for r in folded[:3])
        scan = relate.query(queries.SEARCH, params={"q": query, "limit": 5}, database=DB)
        scan_ok = any(expected.lower() in (r.get(field) or "").lower() for r in scan[:5])
        tag = "accented" if (query, field, expected) in ACCENTED else "ascii ctl"
        print(f"  [{tag}] {query:<14} folded={'HIT' if folded_ok else 'miss'}  scan={'HIT' if scan_ok else 'miss'}  expect {expected}")
        if not folded_ok:
            failures.append(f"folded search missed {query!r}")
        if (query, field, expected) in ACCENTED and scan_ok:
            failures.append(f"scan unexpectedly hit accented {query!r} (before-state changed)")

    if failures:
        print("\nFAIL:")
        for f in failures:
            print(f"  - {f}")
        return 1
    print("\nFILTERED + FOLDING BENCH PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
