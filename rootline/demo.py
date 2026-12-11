"""Rootline demo: the whole story in one deterministic, offline command.

    python -m rootline.demo
"""
import json
import sys

from . import queries, relate


DB = None


def q(query, params=None):
    return relate.query(query, params=params, database=DB)


def line(char="-", n=66):
    print(char * n)


def head(n, title):
    print()
    line("=")
    print(f"{n}. {title}")
    line("=")


def main(db=None):
    global DB
    DB = db
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    print()
    print("ROOTLINE - the family tree of every song")
    print("one Relate file, no server, no API key, no network")
    line()
    stats = q(queries.STATS)
    rels = q(queries.REL_STATS)
    print("store: " + ", ".join(f"{r['c']} {r['label']}" for r in stats))
    print("       " + ", ".join(f"{r['c']} {r['type']}" for r in rels))

    head(1, "THE BACKBONE - what everyone sampled")
    top = q(queries.MOST_SAMPLED, {"limit": 1})
    backbone = None
    if top:
        backbone = top[0]
        print(f"  {backbone['title']} has {backbone['fans']} direct descendant(s) in this store.")
        kids = q(queries.DESCENDANTS, {"id": backbone["id"], "limit": 5})
        for k in kids:
            print(f"    - {k['title']} ({k['hops']} hop{'s' if k['hops'] != 1 else ''})")

    head(2, "THE LONGEST CHAIN - a hit all the way down to its root")
    deep = (q(queries.LONGEST_CHAIN) or [None])[0]
    if deep:
        print(f"  The deepest lineage in the store is {deep['hops']} hops:")
        print("    " + "  ->  ".join(deep["chain"]))

    head(3, "ONE SONG, MANY VOICES - covers meet at a Work node")
    work = (q(queries.MOST_PERFORMED_WORK) or [None])[0]
    if work:
        print(f"  '{work['title']}' is performed by {work['versions']} recording(s) in this store.")
        for a in q(queries.WORK_ARTISTS, {"id": work["id"], "limit": 8}):
            print(f"    - {a['artist']} ({a['versions']} recording{'s' if a['versions'] != 1 else ''})")

    head(4, "SIX DEGREES OF SAMPLING - shortest path between two songs")
    if backbone:
        best = None
        for cand in q(queries.NEWEST_CONNECTED, {"limit": 10}):
            rows = q(queries.BRIDGE, {"a": backbone["id"], "b": cand["id"]})
            if rows and (not best or rows[0]["hops"] > best[1]["hops"]):
                best = (cand, rows[0])
        if best:
            cand, b = best
            print(f"  {b['hops']} hop(s) connect '{backbone['title']}' and '{cand['title']}' ({cand['year']}):")
            print("    " + "  ~  ".join(b["chain"]))
        else:
            print("  no bridge found")

    heaviest = (q(queries.BEST_CLEARANCE) or [None])[0]

    head(5, "CLEARANCE RESEARCH - trace the credits and see the gaps")
    if heaviest:
        c = q(queries.CLEARANCE, {"id": heaviest["id"]})[0]
        old = q(queries.OLDEST_ROOT, {"id": heaviest["id"]})[0]
        print(f"  {heaviest['title']}:")
        print(f"    upstream source recordings: {c['sources']}")
        print(f"    distinct credited artists:  {c['artists']}")
        print(f"    sources with no artist credit in this store: {c['sources'] - c['credited']}")
        g = q(queries.CLEARANCE_GAPS, {"id": heaviest["id"]})[0]
        print(f"    one hop further, to the song each source performs (Work):")
        print(f"      sources linked to a song: {g['with_song']}  ({g['songs']} distinct songs)")
        print(f"      sources with neither credit nor song: {g['unknown']}")
        print(f"    oldest dated source:        {old['oldest'] or 'unknown'}")
        print("    Credits and songs are research leads, not rights-holder information or permission.")

    head(6, "WHAT-IF - inside a Relate transaction, then rolled back")
    if heaviest:
        samples = q(queries.DIRECT_SAMPLES, {"id": heaviest["id"]})
        shown = None
        for s in samples[:4]:
            out = relate.run_script(queries.WHATIF, database=DB, params={
                "from": heaviest["id"], "to": s["id"], "anchor": heaviest["id"]})
            rows = [json.loads(x) for x in out.splitlines() if x.strip()]
            by = {r["step"]: r["sources"] for r in rows}
            shown = (s, by)
            if by.get("after", 0) < by.get("restored", 0):
                break
        if shown:
            s, by = shown
            print(f"  cutting the credit '{heaviest['title']}' -> '{s['title']}':")
            print(f"    upstream sources after cut : {by.get('after')}")
            print(f"    upstream sources restored  : {by.get('restored')}")
            print("    the store is unchanged - the transaction was rolled back")

    head(7, "THE INFLUENTIAL ROOTS")
    for r in q(queries.MOST_INFLUENTIAL, {"limit": 5}):
        print(f"  {r['title']:<40} reaches {r['reach']} recording(s) downstream")

    print()
    line()
    print("Run the interactive version:  python server.py  ->  http://127.0.0.1:8765")
    print()


if __name__ == "__main__":
    import argparse

    ap = argparse.ArgumentParser(description="Rootline guided demo")
    ap.add_argument("--db", default=None, help="Relate store path (default store/rootline.rl)")
    main(ap.parse_args().db)
