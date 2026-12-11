"""Measured before/after for the one-statement provenance dossier (Turn 13).

The dossier answers seven connected questions about one recording - upstream
sources, credited artists, underlying songs, roots, downstream reach,
uncredited sources and the deepest chain - in ONE Relate statement that uses
subquery expressions (COUNT { }, COLLECT { }) and a scoped CALL subquery.

The before path is how the same answers are computed without them: seven
separate aggregate statements, one round trip each, stitched together by the
caller. Both paths run against the committed store and must return identical
numbers; wall ms includes process start and store open (CLI), engine ms is the
engine's own execute time from the envelope.

Run:  python bench/dossier.py   (exit 0 only if all assertions hold)
"""
import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from rootline import dossier, queries, relate  # noqa: E402

DB = ROOT / "store" / "rootline.rl"
REPEATS = 3

# The same seven questions, one statement each: the pre-subquery-expression path.
LEGACY = [
    ("sources", "MATCH (r:Recording {id:$id})-[:SAMPLES*1..8]->(s:Recording) "
                "RETURN count(DISTINCT s) AS v"),
    ("artists", "MATCH (r:Recording {id:$id})-[:SAMPLES*1..8]->(:Recording)-[:BY]->(a:Artist) "
                "RETURN count(DISTINCT a) AS v"),
    ("songs", "MATCH (r:Recording {id:$id})-[:SAMPLES*1..8]->(:Recording)-[:PERFORMED_WORK]->(w:Work) "
              "RETURN count(DISTINCT w) AS v"),
    ("roots", "MATCH (r:Recording {id:$id})-[:SAMPLES*1..8]->(s:Recording) "
              "WHERE NOT (s)-[:SAMPLES]->(:Recording) RETURN count(DISTINCT s) AS v"),
    ("descendants", "MATCH (fan:Recording)-[:SAMPLES*1..6]->(r:Recording {id:$id}) "
                    "RETURN count(DISTINCT fan) AS v"),
    ("unknown_sources", "MATCH (r:Recording {id:$id})-[:SAMPLES*1..8]->(s:Recording) "
                        "WHERE NOT (s)-[:BY]->(:Artist) AND NOT (s)-[:PERFORMED_WORK]->(:Work) "
                        "RETURN count(DISTINCT s) AS v"),
    ("deepest", "MATCH p=(r:Recording {id:$id})-[:SAMPLES*1..8]->(:Recording) "
                "RETURN max(length(p)) AS v"),
]


def timed(fn):
    walls, values, engine = [], [], []
    for _ in range(REPEATS):
        started = time.perf_counter()
        env = fn()
        walls.append((time.perf_counter() - started) * 1000)
        engine.append(env["timings"].get("execute_ms", 0.0))
        row = env["rows"][0] if env["rows"] else {}
        values.append(row.get("v", row))
    if len({repr(v) for v in values}) != 1:
        raise RuntimeError("answer changed across repeated runs")
    return values[0], statistics.median(walls), statistics.median(engine)


def targets(limit=3):
    """A rich sampler, an influential root, and a cover-heavy recording."""
    ids = ["bccaafb3-83a7-406e-aaf7-a03408122e3c",   # Blow My Speakers Up: 39 sources
           "61ef31c0-d65b-4d76-b9bb-80eec6e107de"]   # Amen, Brother: a root, 60 descendants
    cover = relate.query(
        "MATCH (r:Recording) WHERE r.has_work AND r.credited AND r.sampled_count >= 3 "
        "RETURN r.id AS id ORDER BY r.sampled_count DESC LIMIT 1", database=DB)
    if cover:
        ids.append(cover[0]["id"])
    return ids[:limit]


def main():
    print(f"store: {DB}\n")
    failures = []
    legs_all, dos_all = [], []
    print(f"{'recording':<38} {'legacy 7 stmts':>16} {'dossier 1 stmt':>16} {'engine before':>14} {'after':>9}")
    for rid in targets():
        values, leg_wall, leg_engine = {}, [], []
        for name, cypher in LEGACY:
            value, wall, engine = timed(
                lambda q=cypher: relate.query_envelope_cli(q, {"id": rid}, DB))
            values[name] = 0 if value is None else value
            leg_wall.append(wall)
            leg_engine.append(engine)
        row = dossier.dossier(rid, DB)
        got = {"sources": row.get("sources"), "artists": row.get("artists"),
               "songs": row.get("songs"), "roots": row.get("roots"),
               "descendants": row.get("descendants"),
               "unknown_sources": row.get("unknown_sources"),
               "deepest": row.get("deepest") or 0}
        dos_value, dos_wall, dos_engine = timed(
            lambda: relate.query_envelope(queries.DOSSIER, {"id": rid}, DB))
        title = row.get("title") or rid
        print(f"{title[:37]:<38} {sum(leg_wall):>13.0f} ms {dos_wall:>13.0f} ms "
              f"{sum(leg_engine):>11.1f} ms {dos_engine:>6.1f} ms")
        if got != values:
            diff = {k: (values[k], got[k]) for k in values if values[k] != got[k]}
            failures.append(f"{title}: dossier disagrees with the 7 statements: {diff}")
        legs_all.append(sum(leg_wall))
        dos_all.append(dos_wall)
        # engine-side: the one plan must not cost more than the seven plans
        if dos_engine > sum(leg_engine):
            failures.append(f"{title}: dossier engine {dos_engine:.1f} ms > "
                            f"7 statements {sum(leg_engine):.1f} ms")

    if legs_all:
        wall_speed = statistics.median(legs_all) / statistics.median(dos_all)
        print(f"\nround trips: 7 -> 1 per recording")
        print(f"median wall: {statistics.median(legs_all):.0f} ms -> {statistics.median(dos_all):.0f} ms "
              f"({wall_speed:.1f}x, CLI process start included)")
        if wall_speed < 3:
            failures.append(f"wall speedup only {wall_speed:.1f}x")

    if failures:
        print("\nFAIL:")
        for failure in failures:
            print(f"  - {failure}")
        return 1
    print("\nDOSSIER BENCH PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
