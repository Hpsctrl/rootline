"""Build the Relate store from data/seed.json.

Usage: python -m rootline.build [--seed data/seed.json] [--out store/rootline.rl]
"""
import argparse
import json
import sys
import time
from pathlib import Path

from . import fingerprint, relate

ROOT = Path(__file__).resolve().parent.parent


class BuildError(RuntimeError):
    """A seed or output problem the user can fix, reported without a traceback."""


class Raw(str):
    """A pre-rendered Cypher expression (used for typed vector literals)."""


def lit(value):
    """Cypher literal for a Python scalar."""
    if isinstance(value, Raw):
        return str(value)
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, list):
        return "[" + ", ".join(lit(v) for v in value) + "]"
    s = (str(value).replace("\\", "\\\\").replace("'", "\\'")
         .replace("\n", "\\n").replace("\r", "\\r").replace("\t", "\\t"))
    return f"'{s}'"


def map_literal(row):
    return "{" + ", ".join(f"{k}: {lit(v)}" for k, v in row.items()) + "}"


def chunks(seq, size):
    for i in range(0, len(seq), size):
        yield seq[i:i + size]


def load_seed(seed_path):
    """Read and shape-check the seed, with one actionable error per problem."""
    path = Path(seed_path)
    if not path.is_file():
        raise BuildError(f"seed file not found: {seed_path} (the committed seed is data/seed.json)")
    try:
        seed = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise BuildError(f"seed is not valid JSON: {seed_path}: {exc}") from None
    if (not isinstance(seed, dict) or not isinstance(seed.get("nodes"), list)
            or not isinstance(seed.get("edges"), list)):
        raise BuildError(f"seed must be an object with 'nodes' and 'edges' lists: {seed_path}")
    return seed


def build(seed_path, out_path, chunk_size=400):
    seed = load_seed(seed_path)
    out = Path(out_path)
    try:
        if out.exists():
            out.unlink()
        out.parent.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise BuildError(f"cannot write store {out}: {exc}") from None

    lines = []
    by_label = {}
    for node in seed["nodes"]:
        props = {"id": node["id"]}
        for k, v in node.items():
            if k not in ("label", "id") and v not in (None, "", []):
                props[k] = v
        # Deterministic offline fingerprint for Relate's native vector index.
        # Derived only from the committed title/name - no model, no network.
        if node["label"] == "Recording":
            props["vec"] = Raw(fingerprint.cypher_vector(node.get("title", "")))
        elif node["label"] == "Artist":
            props["vec"] = Raw(fingerprint.cypher_vector(node.get("name", "")))
        elif node["label"] == "Work":
            props["vec"] = Raw(fingerprint.cypher_vector(node.get("title", "")))
        by_label.setdefault(node["label"], []).append(props)
    for label, rows in sorted(by_label.items()):
        for part in chunks(rows, chunk_size):
            body = ",\n ".join(map_literal(r) for r in part)
            lines.append(f"UNWIND [{body}] AS row\nCREATE (n:{label})\nSET n = row;")

    # Edges grouped by (type, from label, to label).
    # Edge endpoints in the seed are either raw MBIDs or "Label:MBID" keys
    # (the crawler's internal node keys); normalize both to raw ids.
    index = {n["id"]: n["label"] for n in seed["nodes"]}

    def parse_ref(ref):
        if isinstance(ref, str) and ":" in ref:
            label, raw = ref.split(":", 1)
            if label in ("Recording", "Artist", "Work"):
                return label, raw
        return index.get(ref), ref

    groups = {}
    for e in seed["edges"]:
        fl, f = parse_ref(e["from"])
        tl, t = parse_ref(e["to"])
        if not fl or not tl:
            continue
        etype = e["type"]
        # Read as "(Recording)-[:BY]->(Artist)" instead of the crawler's artist-side edge.
        if (etype, fl, tl) == ("PERFORMED_BY", "Artist", "Recording"):
            etype, f, t, fl, tl = "BY", t, f, "Recording", "Artist"
        groups.setdefault((etype, fl, tl), []).append({"f": f, "t": t})
    for (etype, fl, tl), rows in sorted(groups.items()):
        for part in chunks(rows, chunk_size):
            body = ",\n ".join(map_literal(r) for r in part)
            lines.append(
                f"UNWIND [{body}] AS row\n"
                f"MATCH (a:{fl} {{id: row.f}}), (b:{tl} {{id: row.t}})\n"
                f"CREATE (a)-[:{etype}]->(b);"
            )

    # Derived, graph-computed properties on every Recording: how many
    # recordings sample it (SAMPLES in-degree), whether it links to an
    # underlying Work, and whether it carries an artist credit. Computed
    # from the normalized edge groups above, so the committed store and a
    # fresh rebuild agree exactly. These are the filterable properties of
    # the filtered vector index below (WITH [...] + WHERE inside SEARCH).
    from collections import Counter
    sampled_count = Counter()
    has_work, credited = set(), set()
    for (etype, fl, tl), rows in groups.items():
        if (etype, fl, tl) == ("SAMPLES", "Recording", "Recording"):
            sampled_count.update(r["t"] for r in rows)
        elif (etype, fl, tl) == ("PERFORMED_WORK", "Recording", "Work"):
            has_work.update(r["f"] for r in rows)
        elif (etype, fl, tl) == ("BY", "Recording", "Artist"):
            credited.update(r["f"] for r in rows)
    recording_ids = [p["id"] for p in by_label.get("Recording", [])]
    derived = [{"id": rid, "sampled_count": sampled_count.get(rid, 0),
                "has_work": rid in has_work, "credited": rid in credited}
               for rid in recording_ids]
    for part in chunks(derived, chunk_size):
        body = ",\n ".join(map_literal(r) for r in part)
        lines.append(
            "UNWIND [" + body + "] AS row\n"
            "MATCH (r:Recording {id: row.id})\n"
            "SET r.sampled_count = row.sampled_count, r.has_work = row.has_work, "
            "r.credited = row.credited;"
        )

    for label in by_label:
        lines.append(f"CREATE INDEX {label.lower()}_id FOR (n:{label}) ON (n.id);")

    # Native Relate full-text indexes (BM25) with accent folding
    # (`standard-folding`): stored words and query terms fold to ASCII, so
    # "beyonce", "jurgens" and "celeste" find Beyoncé / Udo Jürgens / Marina
    # Céleste. Without folding those lookups return nothing (measured).
    # verify.ps1 checks one folded rescue; bench/filtered_search.py measures
    # the battery against the old CONTAINS scan.
    fold = " OPTIONS {indexConfig: {`fulltext.analyzer`: 'standard-folding'}};"
    lines.append("CREATE FULLTEXT INDEX recording_title IF NOT EXISTS "
                 "FOR (r:Recording) ON EACH [r.title]" + fold)
    lines.append("CREATE FULLTEXT INDEX artist_name IF NOT EXISTS "
                 "FOR (a:Artist) ON EACH [a.name]" + fold)
    # Work = the underlying song. Searching it by name turns a title into the
    # whole family of recorded versions (the composition side of the graph).
    lines.append("CREATE FULLTEXT INDEX work_title IF NOT EXISTS "
                 "FOR (w:Work) ON EACH [w.title]" + fold)

    # Native Relate vector indexes over the offline fingerprints. Together
    # with the full-text indexes these power the single-statement WRRF hybrid
    # search in queries.HYBRID_SEARCH.
    lines.append(f"CREATE VECTOR INDEX recording_vec IF NOT EXISTS "
                 f"FOR (r:Recording) ON (r.vec) "
                 f"OPTIONS {{indexConfig: {{`vector.dimensions`: {fingerprint.DIM}}}}};")
    lines.append(f"CREATE VECTOR INDEX artist_vec IF NOT EXISTS "
                 f"FOR (a:Artist) ON (a.vec) "
                 f"OPTIONS {{indexConfig: {{`vector.dimensions`: {fingerprint.DIM}}}}};")
    lines.append(f"CREATE VECTOR INDEX work_vec IF NOT EXISTS "
                 f"FOR (w:Work) ON (w.vec) "
                 f"OPTIONS {{indexConfig: {{`vector.dimensions`: {fingerprint.DIM}}}}};")

    # Filtered vector search: a second Recording vector index declaring the
    # derived graph properties with WITH [...]. A search may filter on them
    # with WHERE *inside* SEARCH, before ranking and LIMIT, so only
    # influential originals (sampled_count >= threshold) compete. Only 13 of
    # 8,543 recordings are sampled 10+ times; the unfiltered vector search
    # ranks a near-duplicate ("Amen Brother") above the real original
    # ("Amen, Brother", 50 direct samples). bench/filtered_search.py.
    lines.append(f"CREATE VECTOR INDEX recording_vec_infl IF NOT EXISTS "
                 f"FOR (r:Recording) ON (r.vec) "
                 f"WITH [r.sampled_count, r.has_work, r.credited] "
                 f"OPTIONS {{indexConfig: {{`vector.dimensions`: {fingerprint.DIM}}}}};")

    script = "\n".join(lines)
    started = time.time()
    try:
        relate.run_script(script, database=out)
    except relate.RelateError as exc:
        raise BuildError(f"Relate failed to build {out}: {exc}") from None
    elapsed = time.time() - started
    counts = relate.query(
        "MATCH (n) RETURN labels(n)[0] AS label, count(*) AS n ORDER BY label",
        database=out,
    )
    rels = relate.query("MATCH ()-[r]->() RETURN type(r) AS type, count(*) AS n ORDER BY type",
                        database=out)
    return {"path": str(out), "seconds": round(elapsed, 2),
            "nodes": counts, "relationships": rels,
            "size_bytes": out.stat().st_size if out.is_file() else None}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--seed", default=str(ROOT / "data" / "seed.json"))
    ap.add_argument("--out", default=str(ROOT / "store" / "rootline.rl"))
    args = ap.parse_args()
    try:
        result = build(args.seed, args.out)
    except (BuildError, relate.RelateError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
