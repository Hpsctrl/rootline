"""The same five lineage questions, answered three ways on the same data.

Relate (multi-hop Cypher over the committed store) is compared with a flat
SQLite database of the same rows (recursive CTEs) and a hand-written Python
dict traversal. Reports real latency, lines of query logic, and which
insights each approach finds. Also measures the naive single-hop answer, which
is what a flat table gives you before you write recursion.

Run standalone:  python benchmarks/graph_vs_flat.py
"""
import inspect
import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from benchmarks import common  # noqa: E402
from bench import compare as flat  # noqa: E402

REPEATS = 5


def timed(fn, repeats=REPEATS):
    """Median wall ms (and engine ms when the call returns one) over repeats."""
    walls, engines, values = [], [], []
    for _ in range(repeats):
        started = time.perf_counter()
        res = fn()
        walls.append((time.perf_counter() - started) * 1000)
        if isinstance(res, tuple):
            values.append(res[0])
            engines.append(res[1])
        else:
            values.append(res)
    if len({str(v) for v in values}) != 1:
        raise RuntimeError(f"answer changed across repeated runs: {values}")
    return values[0], statistics.median(walls), (
        statistics.median(engines) if engines and all(e is not None for e in engines) else None)


def anchors(seed):
    """Same A (heaviest borrower), B (most sampled) and C (shares most ancestors with A)."""
    a, b, c = flat.pick_ids(seed)
    adj = {}
    for e in seed["edges"]:
        if e["type"] != "SAMPLES":
            continue
        adj.setdefault(flat.raw(e["from"]), []).append(flat.raw(e["to"]))
    up_a = flat.py_up(adj, a)
    best_c, best_shared = c, -1
    for cand in adj:
        if cand == a:
            continue
        shared = len(up_a & flat.py_up(adj, cand))
        if shared > best_shared:
            best_c, best_shared = cand, shared
    return a, b, best_c, best_shared


def run(repeats=REPEATS):
    seed = common.load_seed()
    a, b, c, shared = anchors(seed)
    sq = flat.make_sqlite(seed)
    adj, und, by_artist = {}, {}, {}
    for e in seed["edges"]:
        if e["type"] == "SAMPLES":
            adj.setdefault(flat.raw(e["from"]), []).append(flat.raw(e["to"]))
            und.setdefault(flat.raw(e["from"]), []).append(flat.raw(e["to"]))
            und.setdefault(flat.raw(e["to"]), []).append(flat.raw(e["from"]))
        elif e["type"] == "PERFORMED_BY":
            by_artist.setdefault(flat.raw(e["to"]), set()).add(flat.raw(e["from"]))

    def cypher(q, params):
        env = common.relate.query_envelope(q, params=params, database=common.STORE)
        rows = env.get("rows") or []
        return (rows[0]["v"] if rows else None), env.get("timings", {}).get("elapsed_ms")

    def sql(q, params):
        return sq.execute(q, params).fetchone()[0]

    questions = [
        ("upstream source recordings of A",
         lambda: cypher(flat.CY_Q1, {"id": a}), lambda: sql(flat.SQL_Q1, {"id": a}),
         lambda: len(flat.py_up(adj, a))),
        ("root recordings of A",
         lambda: cypher(flat.CY_Q2, {"id": a}), lambda: sql(flat.SQL_Q2, {"id": a}),
         lambda: len({n for n in flat.py_up(adj, a) if not adj.get(n)})),
        ("shortest sample path A..C (hops)",
         lambda: cypher(flat.CY_Q3, {"a": a, "b": c}), lambda: sql(flat.SQL_Q3, {"a": a, "b": c}),
         lambda: flat.py_shortest(und, a, c)),
        ("shared ancestors of A and C",
         lambda: cypher(flat.CY_Q4, {"a": a, "b": c}), lambda: sql(flat.SQL_Q4, {"a": a, "b": c}),
         lambda: len(flat.py_up(adj, a) & flat.py_up(adj, c))),
        ("distinct artists upstream of A",
         lambda: cypher(flat.CY_Q5, {"id": a}), lambda: sql(flat.SQL_Q5, {"id": a}),
         lambda: len({x for n in flat.py_up(adj, a) for x in by_artist.get(n, ())})),
    ]

    rows = []
    for name, cq, sqry, pq in questions:
        cv, cw, ce = timed(cq)
        sv, sw, _ = timed(sqry)
        pv, pw, _ = timed(pq)
        rows.append({
            "question": name,
            "cypher": {"value": cv, "engine_ms": round(ce, 2) if ce is not None else None,
                       "wall_ms": round(cw, 2)},
            "sqlite": {"value": sv, "ms": round(sw, 2)},
            "python": {"value": pv, "ms": round(pw, 2)},
            "agree": cv == sv == pv,
        })

    # What a flat single-hop lookup sees before anyone writes recursion.
    direct_cy, direct_wall, direct_ms = timed(
        lambda: cypher("MATCH (r:Recording {id: $id})-[:SAMPLES]->(s:Recording) "
                       "RETURN count(DISTINCT s) AS v", {"id": a}))
    direct_sql = timed(lambda: sq.execute(
        "SELECT count(DISTINCT dst) FROM samples WHERE src = :id", {"id": a}).fetchone()[0])[0]
    all_upstream = rows[0]["cypher"]["value"]

    loc = {
        "cypher": sum(flat.lines(x) for x in (flat.CY_Q1, flat.CY_Q2, flat.CY_Q3,
                                             flat.CY_Q4, flat.CY_Q5)),
        "sqlite": sum(flat.lines(x) for x in (flat.SQL_Q1, flat.SQL_Q2, flat.SQL_Q3,
                                             flat.SQL_Q4, flat.SQL_Q5)),
        "python": flat.lines(inspect.getsource(flat.py_up))
        + flat.lines(inspect.getsource(flat.py_shortest)) + 5,
    }

    insights = {}
    for engine in ("cypher", "sqlite", "python"):
        found = sum(1 for r in rows if r[engine]["value"] == r["cypher"]["value"]
                    and r[engine]["value"] is not None)
        insights[engine] = {"found": found, "missed": len(rows) - found}

    return {
        "anchors": {"A": a, "B": b, "C": c, "shared_upstream_with_A": shared},
        "questions": rows,
        "loc": loc,
        "insights": insights,
        "transitive": {
            "direct_samples": direct_cy,
            "direct_samples_sqlite": direct_sql,
            "eight_hop_sources": all_upstream,
            "missed_by_flat_single_hop": (all_upstream - direct_cy)
            if all_upstream is not None and direct_cy is not None else None,
            "direct_cypher_engine_ms": round(direct_ms, 2) if direct_ms is not None else None,
            "direct_cypher_wall_ms": round(direct_wall, 2),
        },
    }


def report(result):
    print("## Graph vs flat baselines\n")
    print(f"A={result['anchors']['A']}")
    print(f"B={result['anchors']['B']}")
    print(f"C={result['anchors']['C']}  (shared upstream sources with A: "
          f"{result['anchors']['shared_upstream_with_A']})\n")
    print("| question | Relate engine ms | Relate CLI wall ms | SQLite ms | Python ms | answers agree |")
    print("|---|---:|---:|---:|---:|---|")
    for r in result["questions"]:
        eng = "n/a" if r["cypher"]["engine_ms"] is None else f"{r['cypher']['engine_ms']:.2f}"
        print(f"| {r['question']} | {eng} | {r['cypher']['wall_ms']:.1f} "
              f"| {r['sqlite']['ms']:.2f} | {r['python']['ms']:.2f} | {r['agree']} |")
    loc = result["loc"]
    print(f"\nQuery logic: Cypher **{loc['cypher']}** lines, SQLite recursive CTEs "
          f"**{loc['sqlite']}** lines, Python traversal **{loc['python']}** lines.")
    ins = result["insights"]
    print(f"Insights found (of 5): Relate {ins['cypher']['found']}, "
          f"SQLite {ins['sqlite']['found']}, Python {ins['python']['found']}.")
    t = result["transitive"]
    print(f"Transitivity: a flat single-hop lookup finds **{t['direct_samples']}** direct "
          f"samples of A; the multi-hop answer is **{t['eight_hop_sources']}** upstream "
          f"recordings - {t['missed_by_flat_single_hop']} insights missed without recursion.")
    print()


if __name__ == "__main__":
    res = run()
    report(res)
    ok = all(r["agree"] for r in res["questions"])
    sys.exit(0 if ok else 1)
