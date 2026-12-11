"""Exercise the shipped zero-install explorer snapshot against the live store.

    python tests/explorer_smoke.py

Checks that web/explorer.html is truly self-contained (no server, no fetch,
no CDN script), that its embedded snapshot holds the full graph (not the
100-row truncated export), and that browser-side BFS over the snapshot
reproduces the live clearance and bridge answers exactly.
"""
import json
import re
import shutil
import subprocess
import sys
import tempfile
from collections import defaultdict, deque
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from rootline import export_explorer, relate  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
EXPLORER = ROOT / "web" / "explorer.html"
DEMO = "bccaafb3-83a7-406e-aaf7-a03408122e3c"
THINK = "627d6732-e616-41d8-86cd-69d97c2c4d1d"
AMEN = "61ef31c0-d65b-4d76-b9bb-80eec6e107de"


def load_snapshot(html):
    m = re.search(r'id="snapshot">(.*?)</script>', html, re.S)
    assert m, "embedded snapshot script block missing"
    return json.loads(m.group(1))


def bfs(start, adj, max_depth):
    seen, dq = {start: 0}, deque([start])
    while dq:
        n = dq.popleft()
        if seen[n] >= max_depth:
            continue
        for m in adj.get(n, ()):
            if m not in seen:
                seen[m] = seen[n] + 1
                dq.append(m)
    return seen


def main():
    html = EXPLORER.read_text(encoding="utf-8")

    # Self-contained: no network surface. The only http:// allowed is the
    # SVG XML namespace string, which never fetches anything.
    assert "<script src" not in html, "external script found"
    assert "fetch(" not in html, "fetch() found - explorer must run from file://"
    assert "/api/" not in html, "API path found - explorer must not need server.py"
    urls = re.findall(r"https?://[^\s\"'<]+", html)
    assert all(u.startswith("http://www.w3.org/2000/svg") for u in urls), urls[:5]
    for marker in ("Zero-install offline snapshot", "Clearance research (recomputed in your browser)",
                   "Most sampled", "Set A", "Set B", "ranked + typo-tolerant",
                   'id="beats"', "applyHash", "showAll", "chainStep"):
        assert marker in html, marker
    print("PASS  explorer is self-contained (no fetch, no /api/, no external script)")

    snap = load_snapshot(html)
    counts = snap["counts"]
    assert counts["exported_recordings"] == 8543, counts
    assert counts["exported_samples"] == 1252, counts
    assert counts["exported_performed_work"] == 4901, counts
    assert counts["nodes"]["Recording"] == 8543 and counts["relationships"]["SAMPLES"] == 1252, counts
    titles = {r[1] for r in snap["recordings"]}
    assert {"Blow My Speakers Up", "Amen, Brother", "Think (About It)"} <= titles
    print("PASS  snapshot holds the full graph (8,543 recordings / 1,252 SAMPLES / 4,901 PERFORMED_WORK)")

    # Browser-side logic, replayed in Python over the embedded edges.
    up = defaultdict(set)
    for f, t in snap["samples"]:
        up[f].add(t)
    by_rec = {r[0]: r[4] for r in snap["recordings"]}
    works_of = defaultdict(set)
    for f, t in snap["rec_work"]:
        works_of[f].add(t)
    srcs = [s for s in bfs(DEMO, up, 8) if s != DEMO]
    credited = [s for s in srcs if by_rec.get(s)]
    with_song = [s for s in srcs if works_of.get(s)]
    got = {"sources": len(srcs), "artists": len({by_rec[s] for s in credited}),
           "credited": len(credited), "with_song": len(with_song),
           "songs": len({w for s in with_song for w in works_of[s]}),
           "unknown": sum(1 for s in srcs if not by_rec.get(s) and not works_of.get(s))}
    want = {"sources": 39, "artists": 8, "credited": 9, "with_song": 27, "songs": 27, "unknown": 12}
    assert got == want, (got, want)
    assert snap["demo_clearance"] == want, snap["demo_clearance"]
    print("PASS  snapshot BFS clearance == live server (39 / 8 artists / 27 songs / 12 neither)")

    und = defaultdict(set)
    for f, t in snap["samples"]:
        und[f].add(t)
        und[t].add(f)
    assert bfs(THINK, und, 12)[AMEN] == 2
    print("PASS  snapshot bridge Think (About It) ~ Amen, Brother == 2 hops")

    # The shipped JS must at least parse. (DOM execution needs a browser;
    # node --check covers syntax, which is where template mistakes hide.)
    scripts = re.findall(r"<script>(.*?)</script>", html, re.S)
    assert len(scripts) == 1, len(scripts)
    node = shutil.which("node")
    if node:
        with tempfile.TemporaryDirectory() as td:
            js = Path(td) / "explorer.js"
            js.write_text(scripts[0], encoding="utf-8")
            proc = subprocess.run([node, "--check", str(js)], capture_output=True, text=True)
            assert proc.returncode == 0, proc.stderr
        print("PASS  embedded JavaScript parses (node --check)")

        # Execute the shipped script under Node with a minimal DOM stub:
        # boot must render the demo panel, and its own clearance()/bfs()
        # must return the live answers (not just the Python replay above).
        raw_snap = re.search(r'id="snapshot">(.*?)</script>', html, re.S).group(1)
        stub = (
            'const __els={};function __el(s){return __els[s]||='
            '{innerHTML:"",textContent:s==="#snapshot"?__SNAP:"",style:{},dataset:{},'
            'addEventListener(){},querySelectorAll(){return[];}};}\n'
            'global.document={querySelector:(s)=>__el(s),querySelectorAll:()=>[]};\n'
            'global.location={hash:""};\n'
            f"const __SNAP={json.dumps(raw_snap)};\n"
        )
        tail = (
            f'const c=clearance("{DEMO}");console.log("CLEARANCE "+JSON.stringify(c));\n'
            'const und=new Map();for(const [f,ts] of up){if(!und.has(f))und.set(f,new Set());'
            'for(const t of ts){und.get(f).add(t);if(!und.has(t))und.set(t,new Set());und.get(t).add(f);}}\n'
            f'console.log("BRIDGE_HOPS "+bfs("{THINK}",und,12).depth.get("{AMEN}"));\n'
            'console.log("PANEL_HAS_TREE "+__els["#panel"].innerHTML.includes(\'class="node"\'));\n'
            'console.log("RANKED_HAS "+rankSearch("amne brother").hits.slice(0,3).some((r)=>r[1]==="Amen, Brother"));\n'
            'console.log("SCAN_HITS "+scanSearch("amne brother").length);\n'
            'console.log("PATH_EDGES "+(__els["#panel"].innerHTML.match(/class="edge path"/g)||[]).length);\n'
            'console.log("PLACEHOLDER_NODES "+(__els["#panel"].innerHTML.match(/data-id="-\\d+"/g)||[]).length);\n'
            'doSearch("amne brother");\n'
            'console.log("RESULTS_HAS_AMEN "+__els["#results"].innerHTML.includes("Amen, Brother"));\n'
            'console.log("RESULTS_SHOWS_SCAN "+__els["#results"].innerHTML.includes("literal scan: 0 hit(s)"));\n'
            f'const t0=treeSvg("{DEMO}");maxLevel=1000000;const t1=treeSvg("{DEMO}");\n'
            'console.log("TREE_DRAWN "+t0.drawn+"->"+t1.drawn+" HIDDEN "+t0.hidden+"->"+t1.hidden);\n'
            f'selectSong("{AMEN}");const ids=startChain();chainStep();chainStep();\n'
            'console.log("CHAIN "+ids.length+" "+chain.shown+" "+ids.map((n)=>byId.get(n).title).join("|"));\n'
            f'applyHash("#song={AMEN}&a={THINK}&b={AMEN}&q=amne");\n'
            'console.log("DEEPLINK "+state.song.id+" "+state.a+" "+state.b);\n'
            'runBeat(3);\n'
            'console.log("BEAT3_BRIDGE "+__els["#bridgeCard"].innerHTML.includes("2 hop(s)"));\n'
        )
        with tempfile.TemporaryDirectory() as td:
            js = Path(td) / "harness.js"
            js.write_text(stub + scripts[0] + tail, encoding="utf-8")
            proc = subprocess.run([node, str(js)], capture_output=True, text=True, timeout=60)
            assert proc.returncode == 0, proc.stderr
            assert f"CLEARANCE {json.dumps(want, separators=(',', ':'))}" in proc.stdout, proc.stdout
            assert "BRIDGE_HOPS 2" in proc.stdout, proc.stdout
            assert "PANEL_HAS_TREE true" in proc.stdout, proc.stdout
            assert "RANKED_HAS true" in proc.stdout, proc.stdout
            assert "SCAN_HITS 0" in proc.stdout, proc.stdout
            path_edges = re.search(r"PATH_EDGES (\d+)", proc.stdout)
            assert path_edges and int(path_edges.group(1)) > 0, proc.stdout
            assert "PLACEHOLDER_NODES 0" in proc.stdout, proc.stdout
            assert "RESULTS_HAS_AMEN true" in proc.stdout, proc.stdout
            assert "RESULTS_SHOWS_SCAN true" in proc.stdout, proc.stdout
            assert "TREE_DRAWN 33->40 HIDDEN 7->0" in proc.stdout, proc.stdout
            assert ("CHAIN 4 3 Amen, Brother|Bust That Groove|"
                    "Afro Connections at a Hi 5 (In the Eyes of the Hoodlum)|A to G") in proc.stdout, proc.stdout
            assert f"DEEPLINK {AMEN} {THINK} {AMEN}" in proc.stdout, proc.stdout
            assert "BEAT3_BRIDGE true" in proc.stdout, proc.stdout
        print("PASS  embedded JavaScript executes: boot renders tree, clearance 39/8/27/12, bridge 2")
        print("PASS  ranked search rescues a typo and the root path is highlighted")
        print("PASS  beats + deep links: show-all 33->40, 3-hop chain, #song/#a/#b round-trip")
    else:
        print("SKIP  node not on PATH - JavaScript checks skipped")

    # Regeneration from the live store reproduces the same headline facts.
    with tempfile.TemporaryDirectory() as td:
        result = export_explorer.export(str(relate.DEFAULT_DB), Path(td) / "explorer.html")
        assert result["demo_clearance"] == want, result
        assert result["bytes"] > 1_000_000, result["bytes"]
        assert result["counts"]["exported_recordings"] == 8543
        print(f"PASS  regeneration reproduces the snapshot ({result['bytes']:,} bytes in {result['seconds']}s)")

    print("EXPLORER SMOKE PASSED")


if __name__ == "__main__":
    main()
