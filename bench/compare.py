"""Measure the same lineage questions three ways on the same data:

  Cypher  - through Relate (the product's store)
  SQL     - SQLite recursive CTEs over the same seed rows (the flat-table way)
  Python  - hand-written BFS over dicts (the no-database way)

Run after data/seed.json exists:  python bench/compare.py
"""
import json
import sqlite3
import statistics
import sys
import time
import inspect
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from rootline import relate  # noqa: E402

SEED = ROOT / "data" / "seed.json"
DB = ROOT / "store" / "rootline.rl"
REPEATS = 5


def load():
    return json.loads(SEED.read_text(encoding="utf-8"))


def raw(ref):
    """Seed edge endpoints may be 'Label:MBID' keys; the store holds raw MBIDs."""
    return ref.split(":", 1)[1] if isinstance(ref, str) and ":" in ref else ref


def pick_ids(seed):
    """Heaviest borrower, its most-sampled ancestor, and a disconnected-ish second borrower."""
    samples = [e for e in seed["edges"] if e["type"] == "SAMPLES"]
    out_count, in_count = {}, {}
    for e in samples:
        out_count[raw(e["from"])] = out_count.get(raw(e["from"]), 0) + 1
        in_count[raw(e["to"])] = in_count.get(raw(e["to"]), 0) + 1
    borrower = max(out_count, key=out_count.get)
    sampled = max(in_count, key=in_count.get)
    others = sorted((k for k in out_count if k != borrower), key=out_count.get, reverse=True)
    return borrower, sampled, (others[0] if others else borrower)


def make_sqlite(seed):
    db = sqlite3.connect(":memory:")
    db.execute("CREATE TABLE samples (src TEXT, dst TEXT)")
    db.execute("CREATE TABLE performed_by (rec TEXT, artist TEXT)")
    db.execute("CREATE TABLE performed_work (rec TEXT, work TEXT)")
    db.executemany("INSERT INTO samples VALUES (?,?)",
                   [(raw(e["from"]), raw(e["to"])) for e in seed["edges"] if e["type"] == "SAMPLES"])
    # Seed stores artist credits as (PERFORMED_BY, Artist -> Recording); the store flips them to (Recording)-[:BY]->(Artist).
    db.executemany("INSERT INTO performed_by VALUES (?,?)",
                   [(raw(e["to"]), raw(e["from"])) for e in seed["edges"] if e["type"] == "PERFORMED_BY"])
    db.executemany("INSERT INTO performed_work VALUES (?,?)",
                   [(raw(e["from"]), raw(e["to"])) for e in seed["edges"] if e["type"] == "PERFORMED_WORK"])
    db.execute("CREATE INDEX s_src ON samples(src)")
    db.execute("CREATE INDEX s_dst ON samples(dst)")
    return db


# ---------------------------------------------------------------- questions
CY_Q1 = "MATCH (r:Recording {id: $id})-[:SAMPLES*1..8]->(s:Recording) RETURN count(DISTINCT s) AS v"
CY_Q2 = ("MATCH (r:Recording {id: $id})-[:SAMPLES*1..8]->(root:Recording) "
         "WHERE NOT (root)-[:SAMPLES]->(:Recording) RETURN count(DISTINCT root) AS v")
CY_Q3 = ("MATCH (a:Recording {id: $a}), (b:Recording {id: $b}) "
         "MATCH p = ALL SHORTEST (a)-[:SAMPLES*..12]-(b) RETURN min(length(p)) AS v")
CY_Q4 = ("MATCH (a:Recording {id: $a})-[:SAMPLES*1..8]->(x:Recording) "
         "MATCH (x)<-[:SAMPLES*1..8]-(b:Recording {id: $b}) "
         "RETURN count(DISTINCT x) AS v")
CY_Q5 = ("MATCH (r:Recording {id: $id})-[:SAMPLES*1..8]->(s:Recording)-[:BY]->(a:Artist) "
         "RETURN count(DISTINCT a) AS v")

SQL_Q1 = """
WITH RECURSIVE up(id) AS (
  SELECT dst FROM samples WHERE src = :id
  UNION
  SELECT s.dst FROM samples s JOIN up ON s.src = up.id
) SELECT count(*) AS v FROM up
"""
SQL_Q2 = """
WITH RECURSIVE up(id) AS (
  SELECT dst FROM samples WHERE src = :id
  UNION
  SELECT s.dst FROM samples s JOIN up ON s.src = up.id
) SELECT count(*) AS v FROM up u
  WHERE NOT EXISTS (SELECT 1 FROM samples s WHERE s.src = u.id)
"""
# Visit each (recording, hop count) once. The 12-hop bound matches Cypher and
# makes the recursion finite even though edges can be followed both ways.
SQL_Q3 = """
WITH RECURSIVE edges(src, dst) AS (
  SELECT src, dst FROM samples UNION ALL SELECT dst, src FROM samples
), reach(id, hops) AS (
  SELECT :a, 0
  UNION
  SELECT e.dst, r.hops + 1 FROM reach r JOIN edges e ON e.src = r.id
  WHERE r.hops < 12
) SELECT min(hops) AS v FROM reach WHERE id = :b
"""
SQL_Q4 = """
WITH RECURSIVE ua(id) AS (
  SELECT dst FROM samples WHERE src = :a
  UNION SELECT s.dst FROM samples s JOIN ua ON s.src = ua.id
), ub(id) AS (
  SELECT dst FROM samples WHERE src = :b
  UNION SELECT s.dst FROM samples s JOIN ub ON s.src = ub.id
) SELECT count(DISTINCT ua.id) AS v FROM ua JOIN ub ON ua.id = ub.id
"""
SQL_Q5 = """
WITH RECURSIVE up(id) AS (
  SELECT dst FROM samples WHERE src = :id
  UNION
  SELECT s.dst FROM samples s JOIN up ON s.src = up.id
) SELECT count(DISTINCT pb.artist) AS v FROM up JOIN performed_by pb ON pb.rec = up.id
"""


def py_up(adj, start):
    seen, stack = set(), list(adj.get(start, ()))
    while stack:
        n = stack.pop()
        if n in seen:
            continue
        seen.add(n)
        stack.extend(adj.get(n, ()))
    return seen


def py_shortest(und, a, b):
    if a == b:
        return 0
    dist, frontier = {a: 0}, [a]
    while frontier:
        nxt = []
        for n in frontier:
            if dist[n] == 12:
                continue
            for m in und.get(n, ()):
                if m not in dist:
                    dist[m] = dist[n] + 1
                    if m == b:
                        return dist[m]
                    nxt.append(m)
        frontier = nxt
    return None


def lines(s):
    return len([ln for ln in s.strip().splitlines() if ln.strip()]) if s else 0


def main():
    seed = load()
    a, b, c = pick_ids(seed)  # a: heaviest borrower, b: most sampled, c: another borrower
    sq = make_sqlite(seed)
    adj = {}
    und = {}
    for e in seed["edges"]:
        if e["type"] != "SAMPLES":
            continue
        adj.setdefault(raw(e["from"]), []).append(raw(e["to"]))
        und.setdefault(raw(e["from"]), []).append(raw(e["to"]))
        und.setdefault(raw(e["to"]), []).append(raw(e["from"]))
    by_artist = {}
    for e in seed["edges"]:
        if e["type"] == "PERFORMED_BY":
            by_artist.setdefault(raw(e["to"]), set()).add(raw(e["from"]))

    # Pick C as the borrower sharing the most upstream sources with A, so the
    # shared-ancestors and shortest-path questions have interesting answers.
    up_a = py_up(adj, a)
    best_c, best_shared = c, -1
    for cand in adj:
        if cand == a:
            continue
        shared = len(up_a & py_up(adj, cand))
        if shared > best_shared:
            best_c, best_shared = cand, shared
    c = best_c
    print(f"store: {DB}\nA={a}\nB={b}\nC={c} (shared upstream sources with A: {best_shared})\n")

    def cypher(q, params):
        env = relate.query_envelope(q, params=params, database=DB)
        rows = env.get("rows") or []
        return (rows[0]["v"] if rows else None), env.get("timings", {}).get("elapsed_ms")

    def sql(q, params):
        return sq.execute(q, params).fetchone()[0]

    questions = [
        ("upstream source recordings of A", lambda: cypher(CY_Q1, {"id": a}), lambda: sql(SQL_Q1, {"id": a}),
         lambda: len(py_up(adj, a))),
        ("root recordings of A", lambda: cypher(CY_Q2, {"id": a}), lambda: sql(SQL_Q2, {"id": a}),
         lambda: len({n for n in py_up(adj, a) if not adj.get(n)})),
        ("shortest sample path A..C (hops)", lambda: cypher(CY_Q3, {"a": a, "b": c}),
         lambda: sql(SQL_Q3, {"a": a, "b": c}), lambda: py_shortest(und, a, c)),
        ("shared ancestors of A and C", lambda: cypher(CY_Q4, {"a": a, "b": c}), lambda: sql(SQL_Q4, {"a": a, "b": c}),
         lambda: len(py_up(adj, a) & py_up(adj, c))),
        ("distinct artists upstream of A", lambda: cypher(CY_Q5, {"id": a}), lambda: sql(SQL_Q5, {"id": a}),
         lambda: len({x for n in py_up(adj, a) for x in by_artist.get(n, ())})),
    ]

    def timed(fn):
        walls, engines, values = [], [], []
        for _ in range(REPEATS):
            t = time.perf_counter()
            res = fn()
            walls.append((time.perf_counter() - t) * 1000)
            if isinstance(res, tuple):
                values.append(res[0])
                engines.append(res[1])
            else:
                values.append(res)
        if not all(value == values[0] for value in values):
            raise RuntimeError(f"query answer changed across repeated runs: {values}")
        return values[0], statistics.median(walls), (statistics.median(engines) if engines else None)

    print(f"{'question':<36} {'cyph wall':>9} {'cyph eng':>8} {'sql ms':>7} {'py ms':>7}  agree")
    all_agree = True
    for name, cq, sqry, pq in questions:
        cv, cw, ce = timed(cq)
        sv, sw, _ = timed(sqry)
        pv, pw, _ = timed(pq)
        agree = cv == sv == pv
        all_agree = all_agree and agree
        ce_s = f"{ce:.1f}" if ce is not None else "n/a"
        print(f"{name:<36} {cw:>9.1f} {ce_s:>8} {sw:>7.1f} {pw:>7.1f}  {agree}   values c={cv} s={sv} p={pv}")

    cy_lines = sum(lines(x) for x in (CY_Q1, CY_Q2, CY_Q3, CY_Q4, CY_Q5))
    sql_lines = sum(lines(x) for x in (SQL_Q1, SQL_Q2, SQL_Q3, SQL_Q4, SQL_Q5))
    py_lines = lines(inspect.getsource(py_up)) + lines(inspect.getsource(py_shortest)) + 5
    print()
    print(f"query code size: Cypher {cy_lines} lines, SQLite {sql_lines} lines, Python {py_lines} lines")
    return 0 if all_agree else 1


if __name__ == "__main__":
    sys.exit(main())
