"""Before/after benchmark for the zero-install explorer's search.

The shipped `web/explorer.html` carries both search paths:
  - `scanSearch`  - the original literal token-substring scan (kept for honesty)
  - `rankSearch`  - ranked, typo-tolerant search over the embedded snapshot
                    (exact / prefix / substring / edit-distance token scoring)

This script extracts the shipped JavaScript, executes it under Node with a
minimal DOM stub, and asks both functions the same 13 realistic clearance
lookups used by `bench/search_scan.py`. A hit is the expected title (or
artist) in the first three rows.

Run:  python bench/explorer_search.py
Exit code 0 only if the ranked path loses no hit and answers every case.
"""
import json
import re
import shutil
import statistics
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EXPLORER = ROOT / "web" / "explorer.html"
TOP_K = 3
REPEATS = 5

CASES = [
    ("amen brother", "title", "Amen, Brother"),
    ("think about it", "title", "Think (About It)"),
    ("funky drummer part 1", "title", "Funky Drummer, Part 1"),
    ("funky drumer", "title", "Funky Drummer"),
    ("think abuot it", "title", "Think (About It)"),
    ("brother amen", "title", "Amen, Brother"),
    ("uptown funk", "title", "Uptown Funk"),
    ("tik tok", "title", "TiK ToK"),
    ("hallelujah", "title", "Hallelujah"),
    ("more spell on you", "title", "More Spell on You"),
    ("straight outta compton", "title", "Straight Outta Compton"),
    ("winstons", "artist", "The Winstons"),
    ("james brown", "artist", "James Brown"),
]


def load_parts(html):
    snap = re.search(r'id="snapshot">(.*?)</script>', html, re.S).group(1)
    scripts = re.findall(r"<script>(.*?)</script>", html, re.S)
    assert len(scripts) == 1, f"expected one shipped script, found {len(scripts)}"
    return snap, scripts[0]


def main():
    node = shutil.which("node")
    if not node:
        print("SKIP  node not on PATH - explorer search benchmark needs Node")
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
const CASES={json.dumps(CASES)};
for(const [q,kind,expected] of CASES){{
  const ranked=rankSearch(q).hits.slice(0,{TOP_K});
  const scan=scanSearch(q).slice(0,{TOP_K});
  const has=(rows)=>rows.some((r)=>kind==="title"?r[1]===expected:(r[3]||"")===expected);
  const times=[]; for(let i=0;i<{REPEATS};i++){{const t0=performance.now();rankSearch(q);times.push(performance.now()-t0);}}
  times.sort((a,b)=>a-b);
  console.log(JSON.stringify({{q,ranked:has(ranked),scan:has(scan),ms:times[Math.floor(times.length/2)]}}));
}}
"""
    with tempfile.TemporaryDirectory() as td:
        harness = Path(td) / "explorer_search.js"
        harness.write_text(stub + js + tail, encoding="utf-8")
        proc = subprocess.run([node, str(harness)], capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=120)
    if proc.returncode != 0:
        print(proc.stderr)
        return 1

    rows = [json.loads(line) for line in proc.stdout.splitlines() if line.startswith("{")]
    assert len(rows) == len(CASES), (len(rows), proc.stdout)

    scan_hits = ranked_hits = 0
    print(f"{'query':<24} {'expect':<26} {'scan':>5} {'ranked':>6} {'ranked ms':>9}")
    for (query, _kind, expected), row in zip(CASES, rows):
        scan_hits += row["scan"]
        ranked_hits += row["ranked"]
        print(f"{query:<24} {expected:<26} {'HIT' if row['scan'] else 'miss':>5} "
              f"{'HIT' if row['ranked'] else 'miss':>6} {row['ms']:>9.1f}")
    total = len(CASES)
    med = statistics.median(r["ms"] for r in rows)
    print(f"\nhit@{TOP_K}: literal scan {scan_hits}/{total}   ranked {ranked_hits}/{total}")
    print(f"median ranked search: {med:.1f} ms over {len(rows)} queries (embedded snapshot, Node)")

    if ranked_hits < scan_hits:
        print("\nFAIL: ranked search lost a hit against the literal scan")
        return 1
    if ranked_hits < total:
        print("\nFAIL: ranked search missed a case it is expected to answer")
        return 1
    print("\nEXPLORER SEARCH BENCH PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
