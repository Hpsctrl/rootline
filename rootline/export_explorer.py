"""Export a self-contained, zero-install HTML explorer from the Relate store.

    python -m rootline.export_explorer [--db store/rootline.rl] [--out web/explorer.html]

The output is ONE html file with the graph snapshot embedded as JSON: open it
by double-clicking (file://) - no server, no relate CLI, no network, no CDN.
Lineage, clearance and bridge answers are recomputed in the browser over the
embedded SAMPLES / BY / PERFORMED_WORK edges and match the live server for
the demo recording (39 sources / 8 artists / 27 songs / 12 neither).

Trap handled here: under an agent harness `relate query` caps output at 100
rows (--max-rows / RELATE_MAX_ROWS). The exporter forces RELATE_MAX_ROWS=0
for its own queries and asserts the full row counts before writing, so a
truncated export fails loudly instead of shipping a 100-edge graph.
"""
import argparse
import json
import os
import time
from collections import defaultdict, deque
from pathlib import Path

from . import relate

ROOT = Path(__file__).resolve().parent.parent
DEMO_ID = "bccaafb3-83a7-406e-aaf7-a03408122e3c"  # Blow My Speakers Up

REC_Q = ("MATCH (r:Recording) OPTIONAL MATCH (r)-[:BY]->(a:Artist) "
         "RETURN r.id AS id, r.title AS title, r.first_release AS year, "
         "a.id AS aid, a.name AS artist ORDER BY r.title, r.id LIMIT 20000")
SAMPLES_Q = ("MATCH (a:Recording)-[:SAMPLES]->(b:Recording) "
             "RETURN a.id AS f, b.id AS t LIMIT 20000")
PW_Q = ("MATCH (a:Recording)-[:PERFORMED_WORK]->(w:Work) "
        "RETURN a.id AS f, w.id AS t, w.title AS title LIMIT 20000")


def bfs_counts(snapshot):
    """Recompute the demo clearance in Python - the honesty check for the HTML."""
    adj = defaultdict(set)
    for f, t in snapshot["samples"]:
        adj[f].add(t)
    by_rec = {r[0]: r[4] for r in snapshot["recordings"]}  # id -> artist id
    works_of = defaultdict(set)
    for f, t in snapshot["rec_work"]:
        works_of[f].add(t)
    seen, dq = {}, deque([(DEMO_ID, 0)])
    while dq:
        n, d = dq.popleft()
        if d >= 8:
            continue
        for m in adj.get(n, ()):
            if m not in seen:
                seen[m] = d + 1
                dq.append((m, d + 1))
    credited = [s for s in seen if by_rec.get(s)]
    with_song = [s for s in seen if works_of.get(s)]
    return {
        "sources": len(seen),
        "artists": len({by_rec[s] for s in credited}),
        "credited": len(credited),
        "with_song": len(with_song),
        "songs": len({w for s in with_song for w in works_of[s]}),
        "unknown": sum(1 for s in seen if not by_rec.get(s) and not works_of.get(s)),
    }


def build_snapshot(db):
    recs = relate.query(REC_Q, database=db)
    samples = relate.query(SAMPLES_Q, database=db)
    pw = relate.query(PW_Q, database=db)
    stats = {r["label"]: r["c"] for r in relate.query(
        "MATCH (n) WITH labels(n)[0] AS label, count(*) AS c RETURN label, c", database=db)}
    rels = {r["type"]: r["c"] for r in relate.query(
        "MATCH ()-[r]->() RETURN type(r) AS type, count(*) AS c", database=db)}
    recordings, artists = [], {}
    for r in recs:
        recordings.append([r["id"], r["title"] or "", r.get("year") or "",
                           r.get("artist") or "", r.get("aid") or ""])
        if r.get("aid"):
            artists[r["aid"]] = r["artist"] or ""
    works = {e["t"]: e["title"] or "" for e in pw}
    snap = {
        "recordings": recordings,
        "artists": artists,
        "works": works,
        "samples": sorted([e["f"], e["t"]] for e in samples),
        "rec_work": sorted([e["f"], e["t"]] for e in pw),
        "counts": {"nodes": stats, "relationships": rels,
                   "exported_recordings": len(recordings),
                   "exported_samples": len(samples),
                   "exported_performed_work": len(pw)},
        "demo_id": DEMO_ID,
    }
    # Fail loudly on a truncated export instead of shipping a partial graph.
    assert len(recordings) == stats.get("Recording"), (len(recordings), stats)
    assert len(samples) == rels.get("SAMPLES"), (len(samples), rels)
    assert len(pw) == rels.get("PERFORMED_WORK"), (len(pw), rels)
    snap["demo_clearance"] = bfs_counts(snap)
    return snap


def export(db, out):
    started = time.time()
    prev = os.environ.get("RELATE_MAX_ROWS")
    os.environ["RELATE_MAX_ROWS"] = "0"  # lift the harness 100-row output cap
    try:
        snap = build_snapshot(db)
    finally:
        if prev is None:
            os.environ.pop("RELATE_MAX_ROWS", None)
        else:
            os.environ["RELATE_MAX_ROWS"] = prev
    payload = json.dumps(snap, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")
    html = HTML_TEMPLATE.replace("__SNAPSHOT_JSON__", payload)
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(html, encoding="utf-8", newline="\n")
    return {"out": str(out), "bytes": out.stat().st_size,
            "seconds": round(time.time() - started, 2),
            "counts": snap["counts"], "demo_clearance": snap["demo_clearance"]}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=str(relate.DEFAULT_DB))
    ap.add_argument("--out", default=str(ROOT / "web" / "explorer.html"))
    args = ap.parse_args()
    print(json.dumps(export(args.db, args.out), indent=2))


HTML_TEMPLATE = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Rootline explorer (offline snapshot) - the family tree of every song</title>
<style>
  :root{--bg:#0b0d10;--panel:#12151a;--panel2:#171b22;--line:#232a34;--text:#e8ecf1;--dim:#8b95a5;--amber:#ffb454;--teal:#4fd1c5;--violet:#b794f6}
  *{box-sizing:border-box}
  body{margin:0;background:radial-gradient(1200px 600px at 70% -10%,#1a2030 0%,var(--bg) 60%);color:var(--text);font:14px/1.5 -apple-system,"Segoe UI",Roboto,Helvetica,Arial,sans-serif}
  header{padding:20px 26px 14px;border-bottom:1px solid var(--line)}
  .brand{font-weight:800;letter-spacing:.22em;font-size:19px;background:linear-gradient(90deg,var(--amber),var(--teal));-webkit-background-clip:text;background-clip:text;color:transparent}
  .hook{font-size:15px;margin-top:6px;max-width:900px}
  .hook b{color:var(--amber)}
  .sub{color:var(--dim);font-size:12px;margin-top:4px}
  main{display:grid;grid-template-columns:320px 1fr;height:calc(100vh - 152px)}
  aside{border-right:1px solid var(--line);padding:18px;overflow-y:auto}
  section.stage{overflow-y:auto;padding:22px 28px 60px}
  input[type=search]{width:100%;background:var(--panel);color:var(--text);border:1px solid var(--line);border-radius:10px;padding:10px 12px;font-size:14px;outline:none}
  input:focus{border-color:var(--amber)}
  .result{padding:8px 10px;border-radius:8px;cursor:pointer;border:1px solid transparent}
  .result:hover{background:var(--panel);border-color:var(--line)}
  .result .t{font-weight:600}.result .a{color:var(--dim);font-size:12px}
  h3{font-size:11px;text-transform:uppercase;letter-spacing:.14em;color:var(--dim);margin:22px 0 8px}
  .topitem{display:flex;justify-content:space-between;gap:8px;padding:6px 4px;cursor:pointer;border-bottom:1px dashed var(--line)}
  .topitem:hover{color:var(--amber)}.topitem .n{color:var(--dim);font-family:Consolas,monospace;font-size:12px}
  .songhead h1{margin:0;font-size:26px}.songhead .meta{color:var(--dim);margin-top:4px}
  .headrow{display:flex;gap:10px;align-items:flex-start}.headrow .actions{margin-left:auto;display:flex;gap:6px}
  button{background:var(--panel2);color:var(--text);border:1px solid var(--line);border-radius:8px;padding:6px 10px;cursor:pointer;font-size:12px}
  button:hover{border-color:var(--amber);color:var(--amber)}button.on{border-color:var(--amber);color:var(--amber)}
  .card{background:var(--panel);border:1px solid var(--line);border-radius:14px;padding:16px 18px;margin-bottom:14px}
  .bigrow{display:flex;gap:14px;flex-wrap:wrap}
  .big{flex:1;min-width:130px;background:var(--panel2);border:1px solid var(--line);border-radius:12px;padding:12px 14px}
  .big .v{font-size:26px;font-weight:700;color:var(--amber)}.big .k{color:var(--dim);font-size:12px}
  svg{width:100%;height:auto;display:block}
  .node rect{rx:8;fill:var(--panel2);stroke:var(--line)}.node text{fill:var(--text);font-size:11px}.node{cursor:pointer}.node:hover rect{stroke:var(--amber)}
  .edge{stroke:#3a4352;fill:none}
  .edge.path{stroke:var(--amber);stroke-width:2;stroke-dasharray:6 6;animation:dash 1s linear infinite}
  @keyframes dash{to{stroke-dashoffset:-24}}
  @media (prefers-reduced-motion: reduce){.edge.path{animation:none}}
  .hint{color:var(--dim);font-size:11px;margin:6px 2px 2px}
  .legend{display:flex;gap:16px;color:var(--dim);font-size:12px;margin-top:6px;flex-wrap:wrap}
  .dot{display:inline-block;width:9px;height:9px;border-radius:50%;margin-right:5px}
  .list .row{padding:7px 2px;border-bottom:1px dashed var(--line);cursor:pointer}
  .list .row:last-child{border-bottom:none}
  .list .h{color:var(--dim);font-family:Consolas,monospace;font-size:12px;float:right}
  .chain{font-family:Consolas,monospace;font-size:12px;color:var(--dim);word-break:break-word}
  .chain b{color:var(--text)}
  .empty{color:var(--dim);padding:6px 0}
  .pill{display:inline-block;background:var(--panel2);border:1px solid var(--line);border-radius:999px;padding:2px 9px;font-size:11px;color:var(--dim);margin-right:6px}
  .badge{display:inline-block;background:var(--panel2);border:1px solid var(--line);border-radius:999px;padding:0 8px;font-size:11px;color:var(--dim);margin-left:6px}
  .result.work .t{color:var(--teal)}
  .versions{margin-left:14px;border-left:1px solid var(--line)}
  .beats{display:flex;gap:8px;margin-top:10px;flex-wrap:wrap}
  .beats button{background:linear-gradient(180deg,#1b212b,#12151a);border:1px solid var(--line);border-radius:999px;padding:6px 12px;font-size:12px}
  .beats button:hover{border-color:var(--amber);color:var(--amber)}
</style>
</head>
<body>
<header>
  <div class="brand">ROOTLINE</div>
  <div class="hook">Start at a 1969 drum break - <b>3 sample links later</b> you reach a modern hit.
  One more hop to the underlying <b>song</b> shrinks the unknowns in a clearance check from <b>30 to 12</b>.</div>
  <div class="sub">Zero-install offline snapshot: this single file works by double-click - no server, no Relate CLI, no network.
  Search below is ranked and typo-tolerant over the embedded snapshot (the same idea as the app's engine-side search); lineage, clearance and bridge answers are recomputed in your browser. Live hybrid search and transactions run in the full app (<code>python server.py</code>).</div>
  <div class="beats" id="beats" aria-label="demo beats">
    <button data-beat="1">&#9654; Clearance: 30 &rarr; 12</button>
    <button data-beat="2">&#9654; 3-hop chain: Amen, Brother</button>
    <button data-beat="3">&#9654; Bridge: 2 hops</button>
  </div>
</header>
<main>
  <aside>
    <input id="search" type="search" aria-label="Search by recording title or artist" placeholder="Search a title or artist..." autocomplete="off">
    <div id="results"></div>
    <h3>Most sampled</h3>
    <div id="top"></div>
    <h3>How to use this page</h3>
    <p class="empty">1. Click a <b>beat</b> above: the three headline answers, one click each.<br>2. Type a half-remembered title.<br>3. Click a song: lineage tree + clearance numbers appear.<br>
    4. Press <b>Set A</b> on one song and <b>Set B</b> on another, then open Bridge.<br>
    5. Click any node in the tree to change perspective; the URL hash always holds the current view, so you can bookmark or share it.</p>
  </aside>
  <section class="stage">
    <div class="songhead" id="head"></div>
    <div id="panel" style="margin-top:16px"></div>
  </section>
</main>
<script type="application/json" id="snapshot">__SNAPSHOT_JSON__</script>
<script>
"use strict";
const $=(s)=>document.querySelector(s);
const esc=(s)=>String(s??"").replace(/[&<>"]/g,(c)=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));
const SNAP=JSON.parse($("#snapshot").textContent);
const byId=new Map(), up=new Map(), down=new Map(), recWorks=new Map(), workRecs=new Map();
for(const r of SNAP.recordings){ byId.set(r[0],{id:r[0],title:r[1],year:r[2],artist:r[3],aid:r[4]}); }
for(const [f,t] of SNAP.samples){
  if(!up.has(f))up.set(f,new Set()); up.get(f).add(t);
  if(!down.has(t))down.set(t,new Set()); down.get(t).add(f);
}
for(const [f,t] of SNAP.rec_work){
  if(!recWorks.has(f))recWorks.set(f,new Set()); recWorks.get(f).add(t);
  if(!workRecs.has(t))workRecs.set(t,new Set()); workRecs.get(t).add(f);
}
const state={song:null,a:null,b:null};
let maxLevel=20;
const chain={ids:[],shown:0};
const BEAT={amen:"61ef31c0-d65b-4d76-b9bb-80eec6e107de",think:"627d6732-e616-41d8-86cd-69d97c2c4d1d"};
const norm=(s)=>String(s||"").toLowerCase().replace(/[^a-z0-9 ]+/g," ").replace(/\s+/g," ").trim();
const recText=new Map(), recToks=new Map();
for(const r of SNAP.recordings){ const t=norm(r[1]+" "+(r[3]||""));
  recText.set(r[0],t); recToks.set(r[0],[...new Set(t.split(" ").filter(Boolean))]); }
const workText=new Map(), workToks=new Map();
for(const [wid,title] of Object.entries(SNAP.works||{})){ const t=norm(title);
  workText.set(wid,t); workToks.set(wid,[...new Set(t.split(" ").filter(Boolean))]); }
function edit(a,b,cap){
  if(Math.abs(a.length-b.length)>cap) return cap+1;
  let prev=[...Array(b.length+1).keys()];
  for(let i=1;i<=a.length;i++){
    const cur=[i];
    for(let j=1;j<=b.length;j++) cur[j]=Math.min(prev[j]+1,cur[j-1]+1,prev[j-1]+(a[i-1]===b[j-1]?0:1));
    prev=cur;
  }
  return prev[b.length];
}
function tokScore(q,t){
  if(t===q) return 1;
  if(t.startsWith(q)) return .85;
  if(q.length>=4&&t.includes(q)) return .7;
  const cap=q.length>=5?2:1, d=edit(q,t,cap);
  return d===1?.55:(d===2?.3:0);
}
function docScore(qt,toks,text){
  let s=0;
  for(const q of qt){
    let best=0;
    for(const t of toks){ const v=tokScore(q,t); if(v>best)best=v; if(best===1)break; }
    if(!best) return 0;
    s+=best;
  }
  const phrase=qt.join(" ");
  return s+(text.includes(phrase)?.5:0)+(text===phrase?1:0);
}
function bfs(start,adj,maxDepth){
  const depth=new Map([[start,0]]), parent=new Map(), q=[start];
  while(q.length){ const n=q.shift(), d=depth.get(n);
    if(d>=maxDepth)continue;
    for(const m of (adj.get(n)||[])){ if(!depth.has(m)){ depth.set(m,d+1); parent.set(m,n); q.push(m);} }
  }
  return {depth,parent};
}
function chainTo(parent,start,end){
  const out=[]; let cur=end; const guard=new Set();
  while(cur && !guard.has(cur)){ out.unshift(byId.get(cur)?.title||cur); if(cur===start)break; guard.add(cur); cur=parent.get(cur); }
  return out;
}
function chainFor(id){
  const D=bfs(id,down,6);
  let deepest=null;
  for(const [n,d] of D.depth){ if(!deepest||d>D.depth.get(deepest))deepest=n; }
  if(!deepest||deepest===id) return [];
  const out=[]; let cur=deepest;
  while(cur&&cur!==id){ out.unshift(cur); cur=D.parent.get(cur); }
  out.unshift(id);
  return out;
}
function startChain(id){
  id=id||state.song.id;
  chain.ids=chainFor(id); chain.shown=1; render();
  return chain.ids;
}
function chainStep(){
  if(chain.shown<chain.ids.length) chain.shown++;
  render();
  return chain.shown;
}
function playChain(){
  startChain();
  if(chain.ids.length<2) return;
  const t=setInterval(()=>{ if(chainStep()>=chain.ids.length) clearInterval(t); },700);
}
function parseHash(h){
  const out={};
  for(const kv of String(h||"").replace(/^#/,"").split("&")){
    if(!kv) continue;
    const i=kv.indexOf("="); if(i<0) continue;
    out[decodeURIComponent(kv.slice(0,i))]=decodeURIComponent(kv.slice(i+1));
  }
  return out;
}
function writeHash(){
  const q=($("#search")&&$("#search").value)||"";
  const parts=[];
  if(state.song) parts.push("song="+encodeURIComponent(state.song.id));
  if(state.a) parts.push("a="+encodeURIComponent(state.a));
  if(state.b) parts.push("b="+encodeURIComponent(state.b));
  if(q) parts.push("q="+encodeURIComponent(q));
  const h=parts.join("&");
  try{ history.replaceState(null,"","#"+h); }
  catch(e){ try{ location.hash=h; }catch(_){} }
}
function applyHash(h){
  const o=parseHash(h);
  state.a=o.a||null; state.b=o.b||null;
  if(o.q){ $("#search").value=o.q; doSearch(o.q); }
  selectSong(byId.has(o.song)?o.song:(byId.has(SNAP.demo_id)?SNAP.demo_id:SNAP.recordings[0][0]));
  return o;
}
function runBeat(n){
  if(n===1){ selectSong(SNAP.demo_id); }
  else if(n===2){ selectSong(BEAT.amen); playChain(); }
  else if(n===3){ state.a=BEAT.think; state.b=BEAT.amen; selectSong(BEAT.think); }
  return n;
}
function clearance(id){
  const {depth}=bfs(id,up,8); depth.delete(id);
  const srcs=[...depth.keys()];
  const credited=srcs.filter((s)=>byId.get(s)?.aid);
  const artists=new Set(credited.map((s)=>byId.get(s).aid));
  const withSong=srcs.filter((s)=>recWorks.has(s));
  const songs=new Set(withSong.flatMap((s)=>[...recWorks.get(s)]));
  const unknown=srcs.filter((s)=>!byId.get(s)?.aid && !recWorks.has(s));
  return {sources:srcs.length,artists:artists.size,credited:credited.length,with_song:withSong.length,songs:songs.size,unknown:unknown.length};
}
function selectSong(id){
  const s=byId.get(id); if(!s)return; state.song=s;
  if(chain.ids.length&&chain.ids[0]!==id){ chain.ids=[]; chain.shown=0; }
  renderHead(); render(); writeHash();
}
function renderHead(){
  const s=state.song, wy=s.year?String(s.year).slice(0,4):"?";
  $("#head").innerHTML=`<div class="headrow"><div><h1>${esc(s.title)}</h1>
    <div class="meta">${esc(s.artist||"Unknown artist")} &middot; ${wy}</div></div>
    <div class="actions"><button id="setA" class="${state.a===s.id?"on":""}">Set A</button>
    <button id="setB" class="${state.b===s.id?"on":""}">Set B</button></div></div>`;
  $("#setA").onclick=()=>{state.a=s.id;renderHead();renderBridgeInto();writeHash();};
  $("#setB").onclick=()=>{state.b=s.id;renderHead();renderBridgeInto();writeHash();};
}
function treeSvg(id){
  const U=bfs(id,up,6), D=bfs(id,down,4);
  let deepest=null;
  for(const [n,d] of U.depth){ if(!deepest||d>U.depth.get(deepest))deepest=n; }
  const pathSet=new Set();
  if(deepest){ let cur=deepest; while(cur){ pathSet.add(cur); if(cur===id)break; cur=U.parent.get(cur); } }
  const pathHops=deepest?U.depth.get(deepest):0;
  const levels=new Map();
  const put=(nid,lvl)=>{ if(!levels.has(lvl))levels.set(lvl,[]); levels.get(lvl).push(nid); };
  for(const [n,d] of U.depth){ if(n!==id)put(n,-d); }
  put(id,0);
  for(const [n,d] of D.depth){ if(n!==id)put(n,d); }
  const maxDepth=Math.max(1,...[...levels.keys()].map(Math.abs));
  const rowH=36,boxW=168,boxH=24,padX=12,width=Math.max(900,(maxDepth*2+1)*(boxW+24));
  const MAXL=maxLevel, maxCount=Math.max(1,...[...levels.values()].map((v)=>Math.min(v.length,MAXL)));
  const height=Math.max(160,maxCount*rowH+40);
  const cx=(lvl)=>padX+((lvl+maxDepth)/(2*maxDepth))*(width-boxW-2*padX)+boxW/2;
  const pos=new Map(); let hidden=0;
  for(const [lvl,items] of levels){
    items.sort((a,b)=>((pathSet.has(b)?1:0)-(pathSet.has(a)?1:0))||(byId.get(a)?.title||"").localeCompare(byId.get(b)?.title||""));
    if(items.length>MAXL)hidden+=items.length-MAXL;
    const shown=items.slice(0,MAXL);
    shown.forEach((n,i)=>{ const y=(height-(shown.length-1)*rowH)/2+i*rowH;
      pos.set(n,{x:cx(lvl),y,lvl}); });
  }
  let svg=`<svg viewBox="0 0 ${width} ${height}" xmlns="http://www.w3.org/2000/svg">`;
  for(const [n,p] of pos){
    const nbrs=[...(up.get(n)||[]),...(down.get(n)||[])];
    for(const m of nbrs){ const q=pos.get(m); if(!q||m<n)continue;
      const mx=(p.x+q.x)/2;
      const onPath=pathSet.has(n)&&pathSet.has(m)&&(U.parent.get(n)===m||U.parent.get(m)===n);
      svg+=`<path class="edge${onPath?" path":""}" d="M ${p.x+boxW/2} ${p.y+boxH/2} C ${mx} ${p.y+boxH/2}, ${mx} ${q.y+boxH/2}, ${q.x+boxW/2} ${q.y+boxH/2}" stroke-width="1.2"/>`; }
  }
  for(const [nid,p] of pos){
    const isSel=nid===id, isUp=U.depth.has(nid)&&!isSel;
    const color=isSel?"var(--amber)":(isUp?"var(--violet)":"var(--teal)");
    const t=byId.get(nid)?.title||nid, label=t.length>24?t.slice(0,23)+"\u2026":t;
    svg+=`<g class="node" data-id="${esc(nid)}"><title>${esc(t)}</title><rect x="${p.x-boxW/2}" y="${p.y}" width="${boxW}" height="${boxH}" stroke="${color}" ${isSel?'stroke-width="2"':""}/><text x="${p.x}" y="${p.y+16}" text-anchor="middle">${esc(label)}</text></g>`;
  }
  svg+=`</svg>`;
  return {svg,hidden,U,pathHops,drawn:pos.size};
}
function renderBridgeInto(){
  const el=$("#bridgeCard"); if(!el)return;
  if(!state.a||!state.b){ el.innerHTML=`<div class="empty">Pick a song, press <b>Set A</b>, pick another, press <b>Set B</b>.</div>`; return; }
  if(state.a===state.b){ el.innerHTML=`<div class="empty">A and B are the same song.</div>`; return; }
  const und=new Map();
  for(const [f,ts] of up){ if(!und.has(f))und.set(f,new Set()); for(const t of ts){ und.get(f).add(t); if(!und.has(t))und.set(t,new Set()); und.get(t).add(f);} }
  const {depth,parent}=bfs(state.a,und,12);
  if(!depth.has(state.b)){ el.innerHTML=`<div class="empty">No sample path within 12 hops in this snapshot.</div>`; return; }
  const chain=chainTo(parent,state.a,state.b);
  el.innerHTML=`<div class="chain">${chain.map((t,i)=>i===0?`<b>${esc(t)}</b>`:esc(t)).join(" &rarr; ")}</div>
    <div class="legend"><span>${depth.get(state.b)} hop(s) through the sample graph</span></div>`;
}
function render(){
  const s=state.song, id=s.id;
  const {svg,hidden,U,pathHops,drawn}=treeSvg(id);
  let deepest=null;
  for(const [n,d] of U.depth){ if(!deepest||d>U.depth.get(deepest))deepest=n; }
  const rootPath=deepest && deepest!==id && U.depth.get(deepest)>1
    ? `<div class="card"><span class="pill">a root path</span> <b>${esc(byId.get(deepest)?.title||"")}</b> &middot; ${U.depth.get(deepest)} hop(s) back
       <div class="chain" style="margin-top:6px">${chainTo(U.parent,id,deepest).map((t,i)=>i===0?`<b>${esc(t)}</b>`:esc(t)).join(" &rarr; ")}</div></div>`:"";
  const chainCard=chain.ids.length>1&&chain.ids[0]===id
    ? `<div class="card"><span class="pill">chain to a modern hit</span>
       <div class="chain" style="margin-top:6px">${chain.ids.slice(0,chain.shown).map((n,i)=>i===0?`<b>${esc(byId.get(n)?.title||n)}</b>`:esc(byId.get(n)?.title||n)).join(" &rarr; ")}</div>
       <div class="legend"><span>${Math.max(0,chain.shown-1)} / ${chain.ids.length-1} hop(s) revealed</span>
       ${chain.shown<chain.ids.length?`<button id="chainNext">Next hop</button>`:`<button id="chainReplay">Replay</button>`}</div></div>`:"";
  const c=clearance(id);
  const works=[...(recWorks.get(id)||[])].map((w)=>`<span class="pill">${esc(SNAP.works[w]||w)} (${(workRecs.get(w)||new Set()).size} versions)</span>`).join(" ");
  $("#panel").innerHTML=`
    ${rootPath}${chainCard}
    <div class="card">${svg}<div class="legend">
      <span><span class="dot" style="background:var(--violet)"></span>ancestors (sampled)</span>
      <span><span class="dot" style="background:var(--amber)"></span>this recording</span>
      <span><span class="dot" style="background:var(--teal)"></span>legacy (sampled it)</span>
      ${pathHops>1?`<span><span class="dot" style="background:var(--amber)"></span>root path (${pathHops} hop(s)) animated</span>`:""}
      <span>${drawn} node(s) drawn</span>
      ${hidden?`<button id="showAll">show all (+${hidden})</button>`:""}</div></div>
    <div class="card"><h3 style="margin-top:0">Clearance research (recomputed in your browser)</h3>
      <div class="bigrow">
        <div class="big"><div class="v">${c.sources}</div><div class="k">upstream source recordings</div></div>
        <div class="big"><div class="v">${c.artists}</div><div class="k">credited artists (master side)</div></div>
        <div class="big"><div class="v">${c.songs}</div><div class="k">underlying songs (composition side)</div></div>
        <div class="big"><div class="v">${c.sources-c.credited} &rarr; ${c.unknown}</div><div class="k">no artist credit &rarr; neither credit nor song</div></div>
      </div>
      <p class="empty">A sample touches two things: the recording and the song it performs. Credits and songs are research leads, not rights-holder information or permission. ${works?("This recording performs: "+works):""}</p></div>
    <div class="card"><h3 style="margin-top:0">Bridge between two songs</h3><div id="bridgeCard"></div></div>`;
  document.querySelectorAll("svg .node").forEach((el)=>{ el.onclick=()=>selectSong(el.dataset.id); });
  const sa=$("#showAll"); if(sa)sa.onclick=()=>{maxLevel=1000000;render();};
  const cn=$("#chainNext"); if(cn)cn.onclick=chainStep;
  const cr=$("#chainReplay"); if(cr)cr.onclick=playChain;
  renderBridgeInto();
}
function scanSearch(q){
  const nq=norm(q); if(!nq) return [];
  const toks=nq.split(" "), hits=[];
  for(const r of SNAP.recordings){
    const hay=norm(r[1]+" "+(r[3]||""));
    if(toks.every((t)=>hay.includes(t))) hits.push(r);
    if(hits.length>=25)break;
  }
  return hits;
}
function rankSearch(q){
  const nq=norm(q); if(!nq) return {hits:[],workHits:[]};
  const qt=nq.split(" ");
  const hits=SNAP.recordings.map((r)=>({r,s:docScore(qt,recToks.get(r[0]),recText.get(r[0]))}))
    .filter((x)=>x.s>0).sort((a,b)=>b.s-a.s||a.r[1].localeCompare(b.r[1])).slice(0,25).map((x)=>x.r);
  const workHits=Object.entries(SNAP.works||{}).map(([wid,title])=>({wid,title,s:docScore(qt,workToks.get(wid),workText.get(wid))}))
    .filter((x)=>x.s>0).sort((a,b)=>b.s-a.s||a.title.localeCompare(b.title)).slice(0,8).map((x)=>[x.wid,x.title]);
  return {hits,workHits};
}
function doSearch(q){
  if(!norm(q)){ $("#results").innerHTML=""; return; }
  const {hits,workHits}=rankSearch(q);
  const literal=scanSearch(q).length;
  const workHtml=workHits.length?`<h3>Songs &middot; versions meet here</h3>`+workHits.map(([wid,title])=>
    `<div class="result work" data-wid="${esc(wid)}"><div class="t">${esc(title)}<span class="badge">${(workRecs.get(wid)||new Set()).size} versions</span></div>
     <div class="versions" hidden></div></div>`).join(""):"";
  const recHtml=hits.length?`<h3>Recordings</h3>`+hits.map((r)=>{
    const wy=r[2]?String(r[2]).slice(0,4):"?";
    return `<div class="result" data-id="${esc(r[0])}"><div class="t">${esc(r[1])}</div><div class="a">${esc(r[3]||"?")} &middot; ${wy}</div></div>`;
  }).join(""):"";
  $("#results").innerHTML=`<div class="hint">ranked + typo-tolerant &middot; literal scan: ${literal} hit(s)</div>`
    +(workHtml+recHtml||`<div class="empty">No match in this snapshot.</div>`);
  document.querySelectorAll("#results .result:not(.work)").forEach((el)=>{ el.onclick=()=>selectSong(el.dataset.id); });
  document.querySelectorAll("#results .result.work").forEach((el)=>{ el.onclick=()=>{
    const box=el.querySelector(".versions");
    if(!box.hidden){ box.hidden=true; return; }
    const ids=[...(workRecs.get(el.dataset.wid)||[])];
    box.innerHTML=ids.length?ids.map((id)=>byId.get(id)).filter(Boolean).map((r)=>
      `<div class="result v" data-id="${esc(r.id)}"><div class="t">${esc(r.title)}</div><div class="a">${esc(r.artist||"?")} &middot; ${r.year?String(r.year).slice(0,4):"?"}</div></div>`).join(""):`<div class="empty">No versions in this snapshot.</div>`;
    box.hidden=false;
    box.querySelectorAll(".v").forEach((v)=>{ v.onclick=(ev)=>{ ev.stopPropagation(); selectSong(v.dataset.id); }; });
  }; });
}
let timer=null;
$("#search").addEventListener("input",(e)=>{ clearTimeout(timer); timer=setTimeout(()=>{doSearch(e.target.value);writeHash();},150); });
const fanCount=new Map();
for(const [f,t] of SNAP.samples){ fanCount.set(t,(fanCount.get(t)||0)+1); }
const t10=[...fanCount.entries()].sort((a,b)=>b[1]-a[1]||(byId.get(a[0])?.title||"").localeCompare(byId.get(b[0])?.title||"")).slice(0,10);
$("#top").innerHTML=t10.map(([id,n])=>`<div class="topitem" data-id="${esc(id)}"><span>${esc(byId.get(id)?.title||id)}</span><span class="n">${n}</span></div>`).join("");
document.querySelectorAll(".topitem").forEach((el)=>{ el.onclick=()=>selectSong(el.dataset.id); });
document.querySelectorAll("#beats button").forEach((b)=>{ b.onclick=()=>runBeat(Number(b.dataset.beat)); });
applyHash(location.hash);
</script>
</body>
</html>
"""


if __name__ == "__main__":
    main()
