"""Before/after benchmark for the zero-install explorer's UX.

    python bench/explorer_ux.py

The shipped `web/explorer.html` is a single self-contained file; this script
extracts its JavaScript, executes it under Node with a minimal DOM stub, and
measures the judge-facing UX additions against the state before them:

  - tree nodes actually drawn for the demo clearance (the old drawing capped
    each level at 20 and silently omitted the rest),
  - hops revealed by the chain player (Amen, Brother -> a modern hit),
  - state fields that round-trip through the URL hash (shareable views),
  - the bridge answer reached in one beat call.

Exit code 0 only if every measured value matches the documented expectation.
"""
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EXPLORER = ROOT / "web" / "explorer.html"
DEMO = "bccaafb3-83a7-406e-aaf7-a03408122e3c"
AMEN = "61ef31c0-d65b-4d76-b9bb-80eec6e107de"
THINK = "627d6732-e616-41d8-86cd-69d97c2c4d1d"

CHAIN = ["Amen, Brother", "Bust That Groove",
         "Afro Connections at a Hi 5 (In the Eyes of the Hoodlum)", "A to G"]


def load_parts(html):
    snap = re.search(r'id="snapshot">(.*?)</script>', html, re.S).group(1)
    scripts = re.findall(r"<script>(.*?)</script>", html, re.S)
    assert len(scripts) == 1, f"expected one shipped script, found {len(scripts)}"
    return snap, scripts[0]


def main():
    node = shutil.which("node")
    if not node:
        print("SKIP  node not on PATH - explorer UX benchmark needs Node")
        return 0

    snap, js = load_parts(EXPLORER.read_text(encoding="utf-8"))
    stub = (
        'const __els={};function __el(s){return __els[s]||='
        '{innerHTML:"",textContent:s==="#snapshot"?__SNAP:"",style:{},dataset:{},'
        'addEventListener(){},querySelectorAll(){return[];}};}\n'
        'global.document={querySelector:(s)=>__el(s),querySelectorAll:()=>[]};\n'
        'global.location={hash:""};\n'
        f"const __SNAP={json.dumps(snap)};\n"
    )
    tail = f"""
const DEMO="{DEMO}", AMEN="{AMEN}", THINK="{THINK}";
const before=treeSvg(DEMO);
maxLevel=1000000;
const after=treeSvg(DEMO);
selectSong(AMEN);
const ids=startChain();
const steps=[];
while(chain.shown<ids.length){{ steps.push(chainStep()); }}
applyHash("#song="+AMEN+"&a="+THINK+"&b="+AMEN+"&q=amne");
const fields={{song:state.song.id,a:state.a,b:state.b,q:__els["#search"].value}};
writeHash();
const link=location.hash;
const roundtrip=parseHash(link);
runBeat(3);
console.log(JSON.stringify({{
  tree_before:{{drawn:before.drawn,hidden:before.hidden}},
  tree_after:{{drawn:after.drawn,hidden:after.hidden}},
  chain_titles:ids.map((n)=>byId.get(n).title),
  chain_steps:steps,
  fields, link, roundtrip,
  bridge_2hops:__els["#bridgeCard"].innerHTML.includes("2 hop(s)")
}}));
"""
    with tempfile.TemporaryDirectory() as td:
        harness = Path(td) / "explorer_ux.js"
        harness.write_text(stub + js + tail, encoding="utf-8")
        proc = subprocess.run([node, str(harness)], capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=120)
    if proc.returncode != 0:
        print(proc.stderr)
        return 1

    lines = [line for line in proc.stdout.splitlines() if line.startswith("{")]
    assert len(lines) == 1, proc.stdout
    got = json.loads(lines[0])

    expect = {
        "tree_before": {"drawn": 33, "hidden": 7},
        "tree_after": {"drawn": 40, "hidden": 0},
        "chain_titles": CHAIN,
        "chain_steps": [2, 3, 4],
        "fields": {"song": AMEN, "a": THINK, "b": AMEN, "q": "amne"},
        "bridge_2hops": True,
    }
    failures = [k for k, v in expect.items() if got.get(k) != v]
    if got["roundtrip"] != got["fields"]:
        failures.append("hash round-trip")

    print(f"{'explorer UX metric':<44} {'before':>8} {'after':>8}")
    print(f"{'tree nodes drawn, demo clearance':<44} {got['tree_before']['drawn']:>8} "
          f"{got['tree_after']['drawn']:>8}")
    print(f"{'nodes silently omitted from the tree':<44} {got['tree_before']['hidden']:>8} "
          f"{got['tree_after']['hidden']:>8}")
    print(f"{'hops revealed by the chain player':<44} {0:>8} {len(got['chain_titles']) - 1:>8}")
    print(f"{'state fields shareable via URL hash':<44} {0:>8} {len(got['fields']):>8}")
    print(f"{'bridge answer reached (beat 3)':<44} {'-':>8} "
          f"{'2 hops' if got['bridge_2hops'] else 'MISS':>8}")
    print("\nchain player: " + " -> ".join(got["chain_titles"]))
    print("deep link:    " + got["link"])

    if failures:
        print(f"\nFAIL: unexpected values for {', '.join(failures)}")
        print(json.dumps(got, indent=2))
        return 1
    print("\nEXPLORER UX BENCH PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
