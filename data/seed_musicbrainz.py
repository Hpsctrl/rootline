"""Crawl MusicBrainz for music-lineage data and write data/seed.json.

One-time seeding step (needs network). The committed seed.json is what
build_store.py loads into Relate, so the product itself runs offline.

Usage: python data/seed_musicbrainz.py [--max-lookups 600] [--max-depth 4]
"""
import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

UA = {"User-Agent": "RootlineHackathon/1.0 (Devpost submission; contact via repository)"}
BASE = "https://musicbrainz.org/ws/2/"
ROOT = Path(__file__).resolve().parent.parent
CACHE = ROOT / "data" / "cache"
SEED_OUT = ROOT / "data" / "seed.json"

SEEDS = [
    ("Amen, Brother", "The Winstons"),
    ("Funky Drummer", "James Brown"),
    ("Apache", "Incredible Bongo Band"),
    ("Think (About It)", "Lyn Collins"),
    ("More Spell on You", "Eddie Johns"),
    ("La Di Da Di", "Slick Rick"),
    ("Impeach the President", "The Honey Drippers"),
    ("Ashley's Roachclip", "The Soul Searchers"),
    ("Change the Beat", "Beside"),
    ("The Payback", "James Brown"),
    ("One More Time", "Daft Punk"),
    ("Harder, Better, Faster, Stronger", "Daft Punk"),
    ("Stronger", "Kanye West"),
    ("Crazy in Love", "Beyonce"),
    ("My Name Is", "Eminem"),
    ("Hard Knock Life", "Jay-Z"),
    ("Paper Planes", "M.I.A."),
    ("Hung Up", "Madonna"),
    ("Bitter Sweet Symphony", "The Verve"),
    ("Ice Ice Baby", "Vanilla Ice"),
    ("U Can't Touch This", "MC Hammer"),
    ("Gold Digger", "Kanye West"),
    ("Hallelujah", "Leonard Cohen"),
    ("Yesterday", "The Beatles"),
    ("All Along the Watchtower", "Bob Dylan"),
    ("Hurt", "Nine Inch Nails"),
    ("Knockin' on Heaven's Door", "Bob Dylan"),
    ("Jolene", "Dolly Parton"),
    ("Killing Me Softly", "Roberta Flack"),
    ("I Will Always Love You", "Dolly Parton"),
    ("Frontier Psychiatrist", "The Avalanches"),
    ("Since I Left You", "The Avalanches"),
    ("Block Rockin' Beats", "The Chemical Brothers"),
    ("Smells Like Teen Spirit", "Nirvana"),
    ("Wonderwall", "Oasis"),
    ("Jai Ho", "A.R. Rahman"),
    ("Maa Tujhe Salaam", "A.R. Rahman"),
]

DERIVATION_TYPES = {
    "samples material": "SAMPLES",
    "remix": "REMIX_OF",
    "mashes up": "MASHUP_OF",
    "edit": "EDIT_OF",
    "DJ-mix": "DJ_MIX_OF",
    "medley": "MEDLEY_OF",
}

_last_request = 0.0


def throttle():
    global _last_request
    wait = 2.0 - (time.time() - _last_request)
    if wait > 0:
        time.sleep(wait)
    _last_request = time.time()


def api(path, tries=6):
    """GET a MusicBrainz path with cache, throttle and backoff. Returns dict or None."""
    cache_key = urllib.parse.quote(path, safe="")[:200] + ".json"
    cache_file = CACHE / cache_key
    if cache_file.exists():
        try:
            return json.loads(cache_file.read_text(encoding="utf-8"))
        except Exception:
            pass
    for attempt in range(tries):
        throttle()
        try:
            req = urllib.request.Request(BASE + path, headers=UA)
            with urllib.request.urlopen(req, timeout=30) as r:
                data = json.load(r)
            CACHE.mkdir(parents=True, exist_ok=True)
            cache_file.write_text(json.dumps(data), encoding="utf-8")
            return data
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            print(f"    HTTP {e.code}, retry {attempt + 1}/{tries}", file=sys.stderr)
        except Exception as e:
            print(f"    {type(e).__name__}, retry {attempt + 1}/{tries}", file=sys.stderr)
        time.sleep(min(90, 5 * (2 ** attempt)))
    print(f"    giving up: {path}", file=sys.stderr)
    return None


class Graph:
    def __init__(self):
        self.nodes = {}
        self.edges = {}

    def node(self, label, mbid, **props):
        key = f"{label}:{mbid}"
        if key not in self.nodes:
            self.nodes[key] = {"label": label, "id": mbid, **props}
        else:
            for k, v in props.items():
                if v not in (None, "", []) and not self.nodes[key].get(k):
                    self.nodes[key][k] = v
        return key

    def edge(self, rtype, src, dst, **props):
        key = f"{rtype}|{src}|{dst}"
        if key not in self.edges:
            self.edges[key] = {"type": rtype, "from": src, "to": dst, **props}


def artist_credit_key(g, rec):
    for credit in rec.get("artist-credit") or []:
        a = credit.get("artist") or {}
        if a.get("id"):
            return g.node("Artist", a["id"], name=a.get("name") or credit.get("name"))
    return None


def search_recording(title, artist):
    q = urllib.parse.quote(f'recording:"{title}" AND artist:"{artist}"')
    data = api(f"recording/?query={q}&fmt=json&limit=1")
    if not data or not data.get("recordings"):
        return None
    rec = data["recordings"][0]
    if rec.get("score", 0) < 80:
        return None
    return rec


def crawl(max_lookups, max_depth):
    g = Graph()
    queue = []
    looked_up = set()
    for title, artist in SEEDS:
        rec = search_recording(title, artist)
        if not rec:
            print(f"seed not found: {title} - {artist}", file=sys.stderr)
            continue
        queue.append((rec["id"], 0))
        print(f"seed: {title} -> {rec['id']}")
    works = {}
    lookups = 0
    while queue and lookups < max_lookups:
        mbid, depth = queue.pop(0)
        if mbid in looked_up or depth > max_depth:
            continue
        looked_up.add(mbid)
        lookups += 1
        data = api(f"recording/{mbid}?inc=recording-rels+artist-rels+work-rels&fmt=json")
        if not data:
            continue
        rkey = g.node("Recording", mbid, title=data.get("title"),
                      first_release=data.get("first-release-date"),
                      length=data.get("length"))
        akey = artist_credit_key(g, data)
        if akey:
            g.edge("PERFORMED_BY", akey, rkey)
        for rel in data.get("relations") or []:
            rtype = DERIVATION_TYPES.get(rel.get("type"))
            if rtype and rel.get("recording"):
                other = rel["recording"]
                okey = g.node("Recording", other["id"], title=other.get("title"))
                oa = (other.get("artist-credit") or [{}])[0].get("artist") if other.get("artist-credit") else None
                if oa and oa.get("id"):
                    oak = g.node("Artist", oa["id"], name=oa.get("name"))
                    g.edge("PERFORMED_BY", oak, okey)
                if rel.get("direction") == "forward":
                    g.edge(rtype, rkey, okey)
                else:
                    g.edge(rtype, okey, rkey)
                if depth + 1 <= max_depth:
                    queue.append((other["id"], depth + 1))
            elif rel.get("type") == "performance" and rel.get("work"):
                w = rel["work"]
                wkey = g.node("Work", w["id"], title=w.get("title"))
                g.edge("PERFORMED_WORK", rkey, wkey)
                works[w["id"]] = works.get(w["id"], 0) + 1
    print(f"recording lookups: {lookups}, recordings: {sum(1 for n in g.nodes.values() if n['label'] == 'Recording')}")

    # Pull all recordings of the works we touched (covers of the same song).
    for wid in sorted(works, key=lambda w: -works[w])[:80]:
        data = api(f"recording/?work={wid}&fmt=json&limit=100&inc=artist-credits")
        if not data:
            continue
        wkey = f"Work:{wid}"
        for rec in data.get("recordings") or []:
            rkey = g.node("Recording", rec["id"], title=rec.get("title"),
                          first_release=rec.get("first-release-date"))
            g.edge("PERFORMED_WORK", rkey, wkey)
            akey = artist_credit_key(g, rec)
            if akey:
                g.edge("PERFORMED_BY", akey, rkey)
    return g


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--max-lookups", type=int, default=600)
    ap.add_argument("--max-depth", type=int, default=4)
    args = ap.parse_args()
    g = crawl(args.max_lookups, args.max_depth)
    nodes = sorted(g.nodes.values(), key=lambda n: (n["label"], n["id"]))
    edges = sorted(g.edges.values(), key=lambda e: (e["type"], e["from"], e["to"]))
    payload = {
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "source": "MusicBrainz Web Service 2.0",
        "license": "MusicBrainz metadata: core data CC0, supplementary data CC BY-NC-SA 3.0. See https://musicbrainz.org/doc/About/Data_License",
        "seeds": [f"{t} - {a}" for t, a in SEEDS],
        "stats": {
            "nodes": len(nodes),
            "edges": len(edges),
            "recordings": sum(1 for n in nodes if n["label"] == "Recording"),
            "artists": sum(1 for n in nodes if n["label"] == "Artist"),
            "works": sum(1 for n in nodes if n["label"] == "Work"),
        },
        "nodes": nodes,
        "edges": edges,
    }
    SEED_OUT.parent.mkdir(parents=True, exist_ok=True)
    SEED_OUT.write_text(json.dumps(payload, indent=1, ensure_ascii=True), encoding="utf-8")
    print("wrote", SEED_OUT, payload["stats"])


if __name__ == "__main__":
    main()
