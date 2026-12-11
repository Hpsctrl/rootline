"""Smoke test every Rootline query against the committed store.

    python tests/smoke.py

Exit code 0 only if every query runs. verify.ps1 checks the data facts;
this checks that no query is broken by a schema change.
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from rootline import queries, relate  # noqa: E402
from rootline import search  # noqa: E402

failures = 0


def check(name, fn, required=()):
    global failures
    try:
        result = fn()
        for key in required:
            assert result and key in result[0], f"missing column {key}: {result}"
        print(f"PASS  {name}")
        return result
    except Exception as e:  # noqa: BLE001
        failures += 1
        print(f"FAIL  {name}: {e}")
        return None


def main():
    check("STATS", lambda: relate.query(queries.STATS), ("label", "c"))
    check("REL_STATS", lambda: relate.query(queries.REL_STATS), ("type", "c"))
    top = check("MOST_SAMPLED", lambda: relate.query(queries.MOST_SAMPLED, {"limit": 3}), ("id", "title", "fans"))
    if top:
        tid = top[0]["id"]
        check("SEARCH", lambda: relate.query(queries.SEARCH, {"q": top[0]["title"][:4], "limit": 5}), ("id", "title"))

        def fulltext():
            rows, mode = search.search("amen brother", 5)
            assert mode == "fulltext", mode
            assert rows and any(r["title"] == "Amen, Brother" for r in rows), rows
            return rows

        def fuzzy():
            rows, _mode = search.search("amne brother", 5)
            assert rows and any(r["title"] == "Amen, Brother" for r in rows), rows
            return rows

        check("SEARCH_FULLTEXT ranked (punctuation-free)", fulltext, ("id", "title", "score", "tier"))
        check("SEARCH_FULLTEXT fuzzy (one-edit typo)", fuzzy, ("id", "title"))
        check("SONG", lambda: relate.query(queries.SONG, {"id": tid}), ("id", "title"))
        check("ROOTS", lambda: relate.query(queries.ROOTS, {"id": tid, "limit": 5}))
        check("ANCESTORS", lambda: relate.query(queries.ANCESTORS, {"id": tid, "limit": 5}))
        check("DESCENDANTS", lambda: relate.query(queries.DESCENDANTS, {"id": tid, "limit": 5}))
        check("COVERS", lambda: relate.query(queries.COVERS, {"id": tid, "limit": 5}))
        check("CLEARANCE", lambda: relate.query(queries.CLEARANCE, {"id": tid}), ("sources", "artists", "credited"))
        check("CLEARANCE_ARTISTS", lambda: relate.query(queries.CLEARANCE_ARTISTS, {"id": "bccaafb3-83a7-406e-aaf7-a03408122e3c", "limit": 100}), ("artist", "sources", "recordings"))
        check("CLEARANCE_GAPS", lambda: relate.query(queries.CLEARANCE_GAPS, {"id": "bccaafb3-83a7-406e-aaf7-a03408122e3c"}), ("with_song", "songs", "unknown"))
        check("CLEARANCE_SONGS", lambda: relate.query(queries.CLEARANCE_SONGS, {"id": "bccaafb3-83a7-406e-aaf7-a03408122e3c", "limit": 100}), ("song", "versions", "recordings"))
        check("DOSSIER", lambda: relate.query(queries.DOSSIER, {"id": tid}), ("sources", "artists", "songs", "roots", "descendants", "deepest"))
        check("UPSTREAM_EVIDENCE", lambda: relate.query(queries.UPSTREAM_EVIDENCE, {"id": "bccaafb3-83a7-406e-aaf7-a03408122e3c", "limit": 500}), ("id", "title", "hops", "sampled_count", "has_artist", "has_work"))
        check("OLDEST_ROOT", lambda: relate.query(queries.OLDEST_ROOT, {"id": tid}), ("oldest",))
        check("DIRECT_SAMPLES", lambda: relate.query(queries.DIRECT_SAMPLES, {"id": tid}))
        check("ANCESTOR_PATHS", lambda: relate.query(queries.ANCESTOR_PATHS, {"id": tid, "limit": 20}))
        check("DESCENDANT_PATHS", lambda: relate.query(queries.DESCENDANT_PATHS, {"id": tid, "limit": 20}))
        others = relate.query(queries.DESCENDANTS, {"id": tid, "limit": 5})
        if others:
            check("BRIDGE", lambda: relate.query(queries.BRIDGE, {"a": tid, "b": others[-1]["id"]}))
        direct = relate.query(queries.DIRECT_SAMPLES, {"id": tid})
        if direct:
            def whatif():
                out = relate.run_script(queries.WHATIF, params={"from": tid, "to": direct[0]["id"], "anchor": tid})
                return [json.loads(x) for x in out.splitlines() if x.strip()]
            rows = check("WHATIF", whatif, ("step", "sources"))
            if rows:
                assert {r["step"] for r in rows} == {"after", "restored"}, rows
    check("MOST_PERFORMED_WORK", lambda: relate.query(queries.MOST_PERFORMED_WORK))
    check("HEAVIEST_BORROWER", lambda: relate.query(queries.HEAVIEST_BORROWER), ("id", "direct"))
    check("MOST_INFLUENTIAL", lambda: relate.query(queries.MOST_INFLUENTIAL, {"limit": 3}), ("id", "reach"))
    check("BEST_CLEARANCE", lambda: relate.query(queries.BEST_CLEARANCE), ("id", "sources", "artists"))
    print()
    if failures:
        print(f"SMOKE FAILED: {failures} check(s)")
        return 1
    print("SMOKE PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
