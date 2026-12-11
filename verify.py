"""verify.py - cross-platform equivalent of verify.ps1.

Checks the committed Relate store, rebuilds it from data/seed.json into a
temporary folder, and runs the same checks again. Exit code 0 only when every
check passes.

    python verify.py                # checks + rebuild
    python verify.py --skip-rebuild # checks on the committed store only

verify.ps1 is the canonical Windows runner and runs exactly the same checks;
this file exists so a judge on macOS or Linux, or a CI job without
PowerShell, can reproduce the whole verification with one command.
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from rootline import dossier, ghost, queries, relate, search  # noqa: E402

STORE = ROOT / "store" / "rootline.rl"
AMEN = "61ef31c0-d65b-4d76-b9bb-80eec6e107de"  # Amen, Brother

# name, Cypher returning one boolean column v
CHECKS = [
    ("store has at least 1000 recordings",
     "MATCH (r:Recording) RETURN count(r) >= 1000 AS v"),
    ("sample edges present (>= 100)",
     "MATCH ()-[e:SAMPLES]->() RETURN count(e) >= 100 AS v"),
    ("real sample edge: One More Time samples More Spell on You",
     "MATCH (a:Recording {title:'One More Time'})-[:SAMPLES]->(b:Recording {title:'More Spell on You'}) "
     "RETURN count(*) > 0 AS v"),
    ("multi-hop chain of 3+ samples exists",
     "MATCH p = (:Recording)-[:SAMPLES*3..6]->(:Recording) RETURN count(p) > 0 AS v"),
    ("a recording has 10+ upstream sources (clearance)",
     "MATCH (r:Recording)-[:SAMPLES*1..8]->(s:Recording) WITH r, count(DISTINCT s) AS c "
     "RETURN max(c) >= 10 AS v"),
    ("a recording reaches 10+ underlying songs upstream (composition side)",
     "MATCH (r:Recording)-[:SAMPLES*1..8]->(:Recording)-[:PERFORMED_WORK]->(w:Work) "
     "WITH r, count(DISTINCT w) AS c RETURN max(c) >= 10 AS v"),
    ("a Work has 10+ recorded versions (covers)",
     "MATCH (w:Work)<-[:PERFORMED_WORK]-(r:Recording) WITH w, count(r) AS c WHERE c >= 10 "
     "RETURN count(w) > 0 AS v"),
    ("Amen Brother credited to The Winstons",
     "MATCH (r:Recording {title:'Amen, Brother'})-[:BY]->(a:Artist {name:'The Winstons'}) "
     "RETURN count(*) > 0 AS v"),
    ("artist search finds the Winstons",
     "MATCH (a:Artist) WHERE a.name CONTAINS 'Winstons' RETURN count(a) > 0 AS v"),
    ("artist credits exist for the most sampled recording",
     "MATCH (r:Recording {title:'Think (About It)'})-[:BY]->(a:Artist) RETURN count(a) > 0 AS v"),
    ("bridge One More Time..Amen Brother within 10 hops",
     "MATCH (a:Recording {title:'One More Time'}), (b:Recording {title:'Amen, Brother'}) "
     "MATCH p = ALL SHORTEST (a)-[:SAMPLES*..12]-(b) RETURN min(length(p)) <= 10 AS v"),
    ("full-text index finds Amen, Brother from punctuation-free text",
     "MATCH (r:Recording) SEARCH r IN (FULLTEXT INDEX recording_title FOR 'amen brother' LIMIT 5) "
     "SCORE AS score WITH r, score ORDER BY score DESC LIMIT 5 "
     "RETURN count(CASE WHEN r.title = 'Amen, Brother' THEN 1 END) > 0 AS v"),
    ("one-edit fuzzy search finds Amen, Brother from a typo",
     "MATCH (r:Recording) SEARCH r IN (FULLTEXT INDEX recording_title FOR 'amne~1' LIMIT 5) "
     "SCORE AS score WITH r, score ORDER BY score DESC LIMIT 5 "
     "RETURN count(CASE WHEN r.title = 'Amen, Brother' THEN 1 END) > 0 AS v"),
    ("artist full-text index finds The Winstons",
     "MATCH (a:Artist) SEARCH a IN (FULLTEXT INDEX artist_name FOR 'winstons' LIMIT 5) "
     "SCORE AS score RETURN count(CASE WHEN a.name = 'The Winstons' THEN 1 END) > 0 AS v"),
    ("song (Work) full-text index finds Hallelujah",
     "MATCH (w:Work) SEARCH w IN (FULLTEXT INDEX work_title FOR 'hallelujah' LIMIT 5) "
     "SCORE AS score WITH w, score ORDER BY score DESC LIMIT 5 "
     "RETURN count(CASE WHEN w.title = 'Hallelujah' THEN 1 END) > 0 AS v"),
    ("accent-folding index finds Jurgen from ASCII 'jurgens'",
     "MATCH (a:Artist) SEARCH a IN (FULLTEXT INDEX artist_name FOR 'jurgens' LIMIT 5) "
     "SCORE AS score RETURN count(CASE WHEN a.id = '20e903b8-4b5f-414a-a467-dd6e46933d3e' "
     "THEN 1 END) > 0 AS v"),
]

CLEARANCE_PROFILE = (
    "PROFILE MATCH (r:Recording {id:'bccaafb3-83a7-406e-aaf7-a03408122e3c'})"
    "-[:SAMPLES*1..8]->(s:Recording) RETURN count(DISTINCT s) AS v"
)

failed = 0


def ok(name):
    print(f"  PASS  {name}")


def bad(name, why):
    global failed
    failed += 1
    print(f"  FAIL  {name}  ({why})")


def one(db, cypher):
    rows = relate.query(cypher, database=db)
    return rows[0]["v"] if rows else None


def run_checks(db):
    for name, cypher in CHECKS:
        try:
            got = one(db, cypher)
            if got is True:
                ok(name)
            else:
                bad(name, f"got {got!r}, expected True")
        except Exception as exc:  # noqa: BLE001 - report every failure, keep going
            bad(name, str(exc))

    # index exists
    try:
        indexes = json.dumps(relate.query("SHOW INDEXES", database=db))
        if "recording_id" in indexes:
            ok("index on :Recording(id) exists")
        else:
            bad("index on :Recording(id) exists", "recording_id not listed by SHOW INDEXES")
    except Exception as exc:  # noqa: BLE001
        bad("index on :Recording(id) exists", str(exc))

    # native Relate vector indexes (offline fingerprints, no external model)
    name = "native vector indexes exist"
    try:
        indexes = json.dumps(relate.query("SHOW INDEXES", database=db))
        if "recording_vec" in indexes and "artist_vec" in indexes and "work_vec" in indexes:
            ok(name)
        else:
            bad(name, "recording_vec, artist_vec or work_vec not listed by SHOW INDEXES")
    except Exception as exc:  # noqa: BLE001
        bad(name, str(exc))

    # hybrid search rescues a split compound title BM25 alone cannot rank
    name = "native hybrid search beats BM25 on a split compound title"
    try:
        hybrid_rows = search.hybrid("the pay back", 3, db)[0]
        bm25_rows = search.search("the pay back", 3, db)[0]
        hybrid_hit = any((r.get("title") or "").lower() == "the payback" for r in hybrid_rows)
        bm25_hit = any((r.get("title") or "").lower() == "the payback" for r in bm25_rows)
        if hybrid_hit and not bm25_hit:
            ok(name)
        else:
            bad(name, f"hybrid_hit={hybrid_hit}, bm25_hit={bm25_hit}")
    except Exception as exc:  # noqa: BLE001
        bad(name, str(exc))

    # the composition layer is searchable: hybrid rescues a split compound song
    name = "Work hybrid search beats BM25 on a split compound song title"
    try:
        hy_rows = search.work_search("pay back", 3, db)[0]
        bm_rows = search.work_search("pay back", 3, db, bm25=True)[0]
        hy_hit = any((r.get("title") or "").lower() == "the payback" for r in hy_rows)
        bm_hit = any((r.get("title") or "").lower() == "the payback" for r in bm_rows)
        if hy_hit and not bm_hit:
            ok(name)
        else:
            bad(name, f"hybrid_hit={hy_hit}, bm25_hit={bm_hit}")
    except Exception as exc:  # noqa: BLE001
        bad(name, str(exc))

    # one song name resolves to the whole family of versions
    name = "song search returns the whole version family (Hallelujah, 100 versions)"
    try:
        rows = search.work_search("hallelujah", 1, db)[0]
        row = rows[0] if rows else {}
        if row.get("title") == "Hallelujah" and row.get("versions") == 100:
            ok(name)
        else:
            bad(name, f"got {row.get('title')!r} / {row.get('versions')!r} versions")
    except Exception as exc:  # noqa: BLE001
        bad(name, str(exc))

    # connected context: hybrid hit plus multi-hop lineage in one statement
    name = "hybrid search returns connected upstream lineage in one statement"
    try:
        rows = search.hybrid_connected("blw my speakers up", 1, db)[0]
        row = rows[0] if rows else {}
        if (row.get("title") == "Blow My Speakers Up" and row.get("sources") == 39):
            ok(name)
        else:
            bad(name, f"got {row.get('title')!r} / {row.get('sources')!r} sources")
    except Exception as exc:  # noqa: BLE001
        bad(name, str(exc))

    # one-statement dossier: subquery expressions answer seven questions at once
    name = "one-statement dossier agrees with the multi-statement answers"
    try:
        rich = "bccaafb3-83a7-406e-aaf7-a03408122e3c"
        row = dossier.dossier(rich, db)
        summary = relate.query(queries.CLEARANCE, {"id": rich}, database=db)[0]
        gaps = relate.query(queries.CLEARANCE_GAPS, {"id": rich}, database=db)[0]
        got = (row.get("sources"), row.get("artists"), row.get("songs"), row.get("unknown_sources"))
        want = (summary["sources"], summary["artists"], gaps["songs"], gaps["unknown"])
        if got == want:
            ok(name)
        else:
            bad(name, f"dossier {got} != multi-statement {want}")
    except Exception as exc:  # noqa: BLE001
        bad(name, str(exc))

    # ghost explainer: the dossier's unknown count must be nameable, in order
    name = "ghost explainer names the dossier's unknown sources as a queue"
    try:
        rich = "bccaafb3-83a7-406e-aaf7-a03408122e3c"
        result = ghost.ghosts(rich, db)
        total = (result["both"] + result["artist_only"]
                 + result["song_only"] + result["neither"])
        if (result["sources"] == 39 and total == 39 and result["neither"] == 12
                and len(result["ghosts"]) == 12
                and result["ghosts"][0]["title"] == "Get Nekkid"):
            ok(name)
        else:
            bad(name, f"got sources={result['sources']} neither={result['neither']} "
                      f"ghosts={len(result['ghosts'])} top={result['ghosts'][0]['title'] if result['ghosts'] else None!r}")
    except Exception as exc:  # noqa: BLE001
        bad(name, str(exc))

    # plan evidence: the hybrid statement must scan the native vector index
    name = "PROFILE shows a native vector index scan"
    try:
        env = relate.query_envelope("PROFILE " + queries.HYBRID_SEARCH,
                                    params=search.hybrid_params("blow my speakers up", 5),
                                    database=db)
        if "VectorScanMatrix" in json.dumps(env.get("plan")):
            ok(name)
        else:
            bad(name, "VectorScanMatrix absent from the plan")
    except Exception as exc:  # noqa: BLE001
        bad(name, str(exc))

    # filtered vector search: the influential original beats its near-duplicate
    name = "filtered vector search returns the influential original first"
    try:
        rows = search.influential("amen brother", 3, 10, db)[0]
        if rows and rows[0].get("title") == "Amen, Brother" and rows[0].get("sampled_count", 0) >= 10:
            ok(name)
        else:
            bad(name, f"got {rows[0] if rows else None!r}")
    except Exception as exc:  # noqa: BLE001
        bad(name, str(exc))

    # transaction rollback: cut a real sample credit, then prove it is back
    name = "what-if ran in a transaction and rolled back"
    try:
        pair = relate.query(
            "MATCH (a:Recording {title:'One More Time'})-[:SAMPLES]->(b:Recording) "
            "RETURN a.id AS a, b.id AS b LIMIT 1", database=db)[0]
        proc = subprocess.run(
            [sys.executable, "-m", "rootline.cli", "--db", str(db), "whatif",
             "--from", pair["a"], "--to", pair["b"], "--anchor", pair["a"]],
            cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8", errors="replace")
        edge = relate.query(
            f"MATCH (:Recording {{id:'{pair['a']}'}})-[:SAMPLES]->(:Recording {{id:'{pair['b']}'}}) "
            "RETURN count(*) AS v", database=db)[0]["v"]
        if edge == 1 and "restored" in proc.stdout:
            ok(name)
        else:
            bad(name, f"edge count after rollback: {edge}")
    except Exception as exc:  # noqa: BLE001
        bad(name, str(exc))

    # native plan evidence: the 8-hop clearance query must start at an index seek
    name = "PROFILE shows an index seek and relationship expansion"
    try:
        env = relate.query_envelope(CLEARANCE_PROFILE, database=db)
        plan = json.dumps(env.get("plan"))
        if "NodeIndexSeek" in plan and "NeighborWalks" in plan:
            ok(name)
        else:
            bad(name, "NodeIndexSeek or NeighborWalks absent from the plan")
    except Exception as exc:  # noqa: BLE001
        bad(name, str(exc))

    # zero-install explorer: the shipped snapshot must be full-size and server-free
    name = "zero-install explorer ships a full offline snapshot"
    try:
        html = (ROOT / "web" / "explorer.html").read_text(encoding="utf-8")
        if (len(html) > 1_000_000 and "Blow My Speakers Up" in html
                and 'id="snapshot"' in html and "rankSearch" in html
                and "edge.path" in html and 'id="beats"' in html
                and "applyHash" in html and "fetch(" not in html
                and "<script src" not in html):
            ok(name)
        else:
            bad(name, "web/explorer.html missing, small, or needs a server")
    except Exception as exc:  # noqa: BLE001
        bad(name, str(exc))

    # same-recording bridge: the shortest path to itself is 0 hops, not a cycle
    name = "bridge of a recording to itself is 0 hops"
    try:
        rows = relate.query(queries.BRIDGE, {"a": AMEN, "b": AMEN}, database=db)
        if rows and rows[0]["hops"] == 0 and rows[0]["chain"] == ["Amen, Brother"]:
            ok(name)
        else:
            bad(name, f"got {rows!r}")
    except Exception as exc:  # noqa: BLE001
        bad(name, str(exc))

    # adversarial CLI inputs: clean exit codes and messages, never a traceback
    name = "edge cases fail cleanly and leave the store unchanged"
    try:
        proc = subprocess.run(
            [sys.executable, "tests/edge_cases.py", "--db", str(db)],
            cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8", errors="replace")
        if proc.returncode == 0:
            ok(name)
        else:
            tail = (proc.stdout or proc.stderr).strip().splitlines()[-1:]
            bad(name, " ".join(tail))
    except Exception as exc:  # noqa: BLE001
        bad(name, str(exc))

    # judge quickstart: every command in the README reaches a first result
    name = "README quickstart commands reach a first result"
    try:
        proc = subprocess.run(
            [sys.executable, "tests/quickstart.py", "--db", str(db)],
            cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8", errors="replace")
        if proc.returncode == 0:
            ok(name)
        else:
            tail = (proc.stdout or proc.stderr).strip().splitlines()[-4:]
            bad(name, " | ".join(tail))
    except Exception as exc:  # noqa: BLE001
        bad(name, str(exc))

    # web API: one warm native HTTP Query API server answers like the CLI, faster
    name = "web API runs on one warm native HTTP server, 3x+ faster"
    try:
        proc = subprocess.run(
            [sys.executable, "tests/api_smoke.py", "--db", str(db)],
            cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8", errors="replace")
        if proc.returncode == 0:
            ok(name)
        else:
            tail = (proc.stdout or proc.stderr).strip().splitlines()[-4:]
            bad(name, " | ".join(tail))
    except Exception as exc:  # noqa: BLE001
        bad(name, str(exc))

    # domain MCP server: purpose-built tools, not just raw Cypher
    name = "domain MCP server exposes 9 tools over one open store"
    try:
        proc = subprocess.run(
            [sys.executable, "tests/mcp_domain.py", "--db", str(db)],
            cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8", errors="replace")
        if proc.returncode == 0:
            ok(name)
        else:
            tail = (proc.stdout or proc.stderr).strip().splitlines()[-4:]
            bad(name, " | ".join(tail))
    except Exception as exc:  # noqa: BLE001
        bad(name, str(exc))

    # documentation integrity: README/DISCLOSURE claims match the store and the code
    name = "README and DISCLOSURE claims match the store and the code"
    try:
        proc = subprocess.run(
            [sys.executable, "tests/docs_consistency.py", "--db", str(db)],
            cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8", errors="replace")
        if proc.returncode == 0:
            ok(name)
        else:
            tail = (proc.stdout or proc.stderr).strip().splitlines()[-4:]
            bad(name, " | ".join(tail))
    except Exception as exc:  # noqa: BLE001
        bad(name, str(exc))

    # fresh clone: tracked files only, at a path containing a space
    name = "fresh clone runs search and regenerates the explorer byte-identically"
    try:
        proc = subprocess.run(
            [sys.executable, "tests/fresh_clone.py"],
            cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8", errors="replace")
        if proc.returncode == 0:
            ok(name)
        else:
            tail = (proc.stdout or proc.stderr).strip().splitlines()[-4:]
            bad(name, " | ".join(tail))
    except Exception as exc:  # noqa: BLE001
        bad(name, str(exc))


def digest(db):
    """Exact node/relationship inventory, as comparable text."""
    nodes = relate.query(
        "MATCH (n) RETURN labels(n)[0] AS label, count(*) AS c ORDER BY label", database=db)
    rels = relate.query(
        "MATCH ()-[r]->() RETURN type(r) AS type, count(*) AS c ORDER BY type", database=db)
    return json.dumps({"nodes": nodes, "relationships": rels}, sort_keys=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--store", default=str(STORE))
    ap.add_argument("--skip-rebuild", action="store_true")
    args = ap.parse_args()

    try:
        relate.relate_bin()
    except relate.RelateError as exc:
        print(f"FAIL: {exc}")
        return 1

    db = Path(args.store)
    print(f"Checking committed store: {db}")
    committed_digest = None
    if db.exists():
        run_checks(str(db))
        committed_digest = digest(str(db))
    else:
        bad("committed store exists", f"{db} missing")

    if not args.skip_rebuild:
        print("Rebuilding store from data\\seed.json ...")
        out_dir = ROOT / ".verify" / f"verifypy_{os.getpid()}"
        if out_dir.exists():
            shutil.rmtree(out_dir, ignore_errors=True)
        out_dir.mkdir(parents=True, exist_ok=True)
        rebuilt = out_dir / "rootline.rl"
        started = time.time()
        proc = subprocess.run(
            [sys.executable, "-m", "rootline.build", "--out", str(rebuilt)],
            cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8", errors="replace")
        elapsed = time.time() - started
        if proc.returncode != 0:
            print("FAIL: rebuild failed")
            print(proc.stderr.strip() or proc.stdout.strip())
            return 1
        print(f"Checking rebuilt store: {rebuilt}  (rebuild {elapsed:.1f}s)")
        run_checks(str(rebuilt))
        # The committed store must be exactly what the committed seed rebuilds
        # to, not merely "above the thresholds" (catches a stale store).
        if committed_digest is not None and digest(str(rebuilt)) == committed_digest:
            print("  PASS  rebuilt store matches the committed store exactly")
        else:
            bad("rebuilt store matches the committed store exactly",
                "node/relationship inventory differs")
        shutil.rmtree(out_dir, ignore_errors=True)

    if failed:
        print(f"VERIFY FAILED: {failed} check(s)")
        return 1
    print("VERIFY PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
