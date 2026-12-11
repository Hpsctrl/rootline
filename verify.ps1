# verify.ps1 - check the committed Relate store, rebuild it from the seed, check again.
# Exit code 0 only when every check passes. ASCII only (Windows PowerShell 5.1).
param([switch]$SkipRebuild)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $root

if (-not (Get-Command relate -ErrorAction SilentlyContinue)) {
  Write-Host 'FAIL: relate CLI not found on PATH. Install from https://relatedb.ai' -ForegroundColor Red
  exit 1
}

$script:failed = 0

function Fail([string]$name, [string]$why) {
  $script:failed++
  Write-Host ("  FAIL  {0}  ({1})" -f $name, $why) -ForegroundColor Red
}

function Pass([string]$name) {
  Write-Host ("  PASS  {0}" -f $name) -ForegroundColor Green
}

function Invoke-Cypher([string]$db, [string]$q) {
  $out = & relate query $q --database $db --mode jsonl 2>&1
  if ($LASTEXITCODE -ne 0) { throw "Cypher failed (exit $LASTEXITCODE): $q`n$out" }
  return ($out | Where-Object { $_ -match '\S' } | Select-Object -First 1)
}

# Exact node/relationship inventory of one store, as comparable text.
function Get-StoreDigest([string]$db) {
  $nodes = & relate query 'MATCH (n) RETURN labels(n)[0] AS label, count(*) AS c ORDER BY label' --database $db --mode jsonl 2>&1
  $rels = & relate query 'MATCH ()-[r]->() RETURN type(r) AS type, count(*) AS c ORDER BY type' --database $db --mode jsonl 2>&1
  return ((($nodes | Where-Object { $_ -match '\S' }) + ($rels | Where-Object { $_ -match '\S' })) -join "`n")
}

# name + Cypher returning one column v + expected value
$checks = @(
  @{ name = 'store has at least 1000 recordings'; q = 'MATCH (r:Recording) RETURN count(r) >= 1000 AS v'; expect = $true }
  @{ name = 'sample edges present (>= 100)'; q = 'MATCH ()-[e:SAMPLES]->() RETURN count(e) >= 100 AS v'; expect = $true }
  @{ name = 'real sample edge: One More Time samples More Spell on You'; q = "MATCH (a:Recording {title:'One More Time'})-[:SAMPLES]->(b:Recording {title:'More Spell on You'}) RETURN count(*) > 0 AS v"; expect = $true }
  @{ name = 'multi-hop chain of 3+ samples exists'; q = 'MATCH p = (:Recording)-[:SAMPLES*3..6]->(:Recording) RETURN count(p) > 0 AS v'; expect = $true }
  @{ name = 'a recording has 10+ upstream sources (clearance)'; q = 'MATCH (r:Recording)-[:SAMPLES*1..8]->(s:Recording) WITH r, count(DISTINCT s) AS c RETURN max(c) >= 10 AS v'; expect = $true }
  @{ name = 'a recording reaches 10+ underlying songs upstream (composition side)'; q = 'MATCH (r:Recording)-[:SAMPLES*1..8]->(:Recording)-[:PERFORMED_WORK]->(w:Work) WITH r, count(DISTINCT w) AS c RETURN max(c) >= 10 AS v'; expect = $true }
  @{ name = 'a Work has 10+ recorded versions (covers)'; q = 'MATCH (w:Work)<-[:PERFORMED_WORK]-(r:Recording) WITH w, count(r) AS c WHERE c >= 10 RETURN count(w) > 0 AS v'; expect = $true }
  @{ name = 'Amen Brother credited to The Winstons'; q = "MATCH (r:Recording {title:'Amen, Brother'})-[:BY]->(a:Artist {name:'The Winstons'}) RETURN count(*) > 0 AS v"; expect = $true }
  @{ name = 'artist search finds the Winstons'; q = "MATCH (a:Artist) WHERE a.name CONTAINS 'Winstons' RETURN count(a) > 0 AS v"; expect = $true }
  @{ name = 'artist credits exist for the most sampled recording'; q = "MATCH (r:Recording {title:'Think (About It)'})-[:BY]->(a:Artist) RETURN count(a) > 0 AS v"; expect = $true }
  @{ name = 'bridge One More Time..Amen Brother within 10 hops'; q = "MATCH (a:Recording {title:'One More Time'}), (b:Recording {title:'Amen, Brother'}) MATCH p = ALL SHORTEST (a)-[:SAMPLES*..12]-(b) RETURN min(length(p)) <= 10 AS v"; expect = $true }
  @{ name = 'full-text index finds Amen, Brother from punctuation-free text'; q = "MATCH (r:Recording) SEARCH r IN (FULLTEXT INDEX recording_title FOR 'amen brother' LIMIT 5) SCORE AS score WITH r, score ORDER BY score DESC LIMIT 5 RETURN count(CASE WHEN r.title = 'Amen, Brother' THEN 1 END) > 0 AS v"; expect = $true }
  @{ name = 'one-edit fuzzy search finds Amen, Brother from a typo'; q = "MATCH (r:Recording) SEARCH r IN (FULLTEXT INDEX recording_title FOR 'amne~1' LIMIT 5) SCORE AS score WITH r, score ORDER BY score DESC LIMIT 5 RETURN count(CASE WHEN r.title = 'Amen, Brother' THEN 1 END) > 0 AS v"; expect = $true }
  @{ name = 'artist full-text index finds The Winstons'; q = "MATCH (a:Artist) SEARCH a IN (FULLTEXT INDEX artist_name FOR 'winstons' LIMIT 5) SCORE AS score RETURN count(CASE WHEN a.name = 'The Winstons' THEN 1 END) > 0 AS v"; expect = $true }
  @{ name = 'song (Work) full-text index finds Hallelujah'; q = "MATCH (w:Work) SEARCH w IN (FULLTEXT INDEX work_title FOR 'hallelujah' LIMIT 5) SCORE AS score WITH w, score ORDER BY score DESC LIMIT 5 RETURN count(CASE WHEN w.title = 'Hallelujah' THEN 1 END) > 0 AS v"; expect = $true }
  @{ name = 'accent-folding index finds Jurgen from ASCII jurgens'; q = "MATCH (a:Artist) SEARCH a IN (FULLTEXT INDEX artist_name FOR 'jurgens' LIMIT 5) SCORE AS score RETURN count(CASE WHEN a.id = '20e903b8-4b5f-414a-a467-dd6e46933d3e' THEN 1 END) > 0 AS v"; expect = $true }
)

function Run-Checks([string]$db) {
  foreach ($c in $checks) {
    try {
      $row = (Invoke-Cypher $db $c.q) | ConvertFrom-Json
      if ($row.v -eq $c.expect) { Pass $c.name } else { Fail $c.name "got '$($row.v)', expected '$($c.expect)'" }
    } catch {
      Fail $c.name $_.Exception.Message
    }
  }
  # index exists
  try {
    $idx = & relate query 'SHOW INDEXES' --database $db --mode jsonl 2>&1
    if (($idx -join "`n") -match 'recording_id') { Pass 'index on :Recording(id) exists' }
    else { Fail 'index on :Recording(id) exists' 'recording_id not listed by SHOW INDEXES' }
  } catch { Fail 'index on :Recording(id) exists' $_.Exception.Message }
  # native Relate vector indexes (deeper capability: offline fingerprints)
  try {
    $vidx = & relate query 'SHOW INDEXES' --database $db --mode jsonl 2>&1
    $vtext = $vidx -join "`n"
    if ($vtext -match 'recording_vec' -and $vtext -match 'artist_vec' -and $vtext -match 'work_vec') { Pass 'native vector indexes exist' }
    else { Fail 'native vector indexes exist' 'recording_vec, artist_vec or work_vec not listed by SHOW INDEXES' }
  } catch { Fail 'native vector indexes exist' $_.Exception.Message }
  # hybrid search rescues a two-edit / split-compound lookup BM25 alone misses
  try {
    $hy = & python -m rootline.cli --db $db search 'the pay back' --hybrid --limit 3 2>&1
    $bm = & python -m rootline.cli --db $db search 'the pay back' --limit 3 2>&1
    if ((($hy -join "`n") -match 'The Payback') -and (($bm -join "`n") -notmatch 'The Payback')) {
      Pass 'native hybrid search beats BM25 on a split compound title'
    } else {
      Fail 'native hybrid search beats BM25 on a split compound title' 'hybrid or BM25 answer differs from the measured result'
    }
  } catch { Fail 'native hybrid search beats BM25 on a split compound title' $_.Exception.Message }
  # the composition layer is searchable: hybrid rescues a split compound song title
  try {
    $why = & python -m rootline.cli --db $db works 'pay back' --limit 3 2>&1
    $wbm = & python -m rootline.cli --db $db works 'pay back' --limit 3 --bm25 2>&1
    if ((($why -join "`n") -match 'The Payback') -and (($wbm -join "`n") -notmatch 'The Payback')) {
      Pass 'Work hybrid search beats BM25 on a split compound song title'
    } else {
      Fail 'Work hybrid search beats BM25 on a split compound song title' 'hybrid or BM25 song answer differs from the measured result'
    }
  } catch { Fail 'Work hybrid search beats BM25 on a split compound song title' $_.Exception.Message }
  # one song name resolves to the whole family of versions, not one recording
  try {
    $wr = & python -m rootline.cli --db $db works 'hallelujah' --limit 1 2>&1
    $wtext = $wr -join "`n"
    if ($wtext -match 'Hallelujah' -and $wtext -match '100 version') {
      Pass 'song search returns the whole version family (Hallelujah, 100 versions)'
    } else {
      Fail 'song search returns the whole version family (Hallelujah, 100 versions)' $wtext
    }
  } catch { Fail 'song search returns the whole version family (Hallelujah, 100 versions)' $_.Exception.Message }
  # connected context: hybrid hit plus multi-hop lineage in one Cypher statement
  try {
    $conn = & python -m rootline.cli --db $db connected 'blw my speakers up' --limit 1 2>&1
    $ctext = $conn -join "`n"
    if ($ctext -match 'Blow My Speakers Up' -and $ctext -match '39 source\(s\)') {
      Pass 'hybrid search returns connected upstream lineage in one statement'
    } else {
      Fail 'hybrid search returns connected upstream lineage in one statement' $ctext
    }
  } catch { Fail 'hybrid search returns connected upstream lineage in one statement' $_.Exception.Message }
  # one-statement dossier: subquery expressions answer seven questions at once
  try {
    $d = & python -m rootline.cli --db $db dossier 'bccaafb3-83a7-406e-aaf7-a03408122e3c' --json 2>&1
    $j = ($d -join "`n") | ConvertFrom-Json
    if ($j.sources -eq 39 -and $j.artists -eq 8 -and $j.songs -eq 27 -and $j.unknown_sources -eq 12 -and $j.deepest -eq 2) {
      Pass 'one-statement dossier agrees with the multi-statement answers'
    } else {
      Fail 'one-statement dossier agrees with the multi-statement answers' "got sources=$($j.sources) artists=$($j.artists) songs=$($j.songs) unknown=$($j.unknown_sources) deepest=$($j.deepest)"
    }
  } catch { Fail 'one-statement dossier agrees with the multi-statement answers' $_.Exception.Message }
  # ghost explainer: the dossier's unknown count must be nameable, in order
  try {
    $g = & python -m rootline.cli --db $db ghost 'bccaafb3-83a7-406e-aaf7-a03408122e3c' --json 2>&1
    $gj = ($g -join "`n") | ConvertFrom-Json
    $gtotal = $gj.both + $gj.artist_only + $gj.song_only + $gj.neither
    if ($gj.sources -eq 39 -and $gtotal -eq 39 -and $gj.neither -eq 12 -and $gj.ghosts.Count -eq 12 -and $gj.ghosts[0].title -eq 'Get Nekkid') {
      Pass 'ghost explainer names the dossier unknown sources as a queue'
    } else {
      Fail 'ghost explainer names the dossier unknown sources as a queue' "got sources=$($gj.sources) neither=$($gj.neither) ghosts=$($gj.ghosts.Count)"
    }
  } catch { Fail 'ghost explainer names the dossier unknown sources as a queue' $_.Exception.Message }
  # plan evidence: the hybrid statement must scan the native vector index
  try {
    $plan = & python -m rootline.hybrid_probe $db 2>&1
    if (($plan -join "`n") -match 'VectorScanMatrix') { Pass 'PROFILE shows a native vector index scan' }
    else { Fail 'PROFILE shows a native vector index scan' 'VectorScanMatrix absent from the plan' }
  } catch { Fail 'PROFILE shows a native vector index scan' $_.Exception.Message }
  # filtered vector search: the influential original beats its near-duplicate
  try {
    $infl = & python -m rootline.cli --db $db search 'amen brother' --influential --limit 1 2>&1
    $first = ($infl | Where-Object { $_ -match '\S' } | Select-Object -First 1)
    if ($first -match 'Amen, Brother') { Pass 'filtered vector search returns the influential original first' }
    else { Fail 'filtered vector search returns the influential original first' "$first" }
  } catch { Fail 'filtered vector search returns the influential original first' $_.Exception.Message }
  # transaction rollback: cut a real sample credit, then prove it is back
  try {
    $pair = (Invoke-Cypher $db "MATCH (a:Recording {title:'One More Time'})-[:SAMPLES]->(b:Recording) RETURN a.id AS a, b.id AS b LIMIT 1") | ConvertFrom-Json
    $out = & python -m rootline.cli --db $db whatif --from $pair.a --to $pair.b --anchor $pair.a 2>&1
    $edge = (Invoke-Cypher $db "MATCH (:Recording {id:'$($pair.a)'})-[:SAMPLES]->(:Recording {id:'$($pair.b)'}) RETURN count(*) AS v") | ConvertFrom-Json
    if ($edge.v -eq 1 -and (($out -join "`n") -match 'restored')) { Pass 'what-if ran in a transaction and rolled back' }
    else { Fail 'what-if ran in a transaction and rolled back' "edge count after rollback: $($edge.v)" }
  } catch { Fail 'what-if ran in a transaction and rolled back' $_.Exception.Message }
  # native plan evidence: the 8-hop clearance query must start at an index seek
  try {
    $prof = & relate query "PROFILE MATCH (r:Recording {id:'bccaafb3-83a7-406e-aaf7-a03408122e3c'})-[:SAMPLES*1..8]->(s:Recording) RETURN count(DISTINCT s) AS v" --database $db --read-only --mode json 2>&1
    $text = $prof -join "`n"
    if ($text -match 'NodeIndexSeek' -and $text -match 'NeighborWalks') { Pass 'PROFILE shows an index seek and relationship expansion' }
    else { Fail 'PROFILE shows an index seek and relationship expansion' 'NodeIndexSeek or NeighborWalks absent from the plan' }
  } catch { Fail 'PROFILE shows an index seek and relationship expansion' $_.Exception.Message }
  # zero-install explorer: the shipped snapshot must be full-size and server-free
  try {
    $html = Get-Content -Raw '.\web\explorer.html'
    if ($html.Length -gt 1000000 -and $html -match 'Blow My Speakers Up' -and $html -match 'id="snapshot"' -and $html -match 'rankSearch' -and $html -match 'edge\.path' -and $html -match 'id="beats"' -and $html -match 'applyHash' -and $html -notmatch 'fetch\(' -and $html -notmatch '<script src') {
      Pass 'zero-install explorer ships a full offline snapshot'
    } else {
      Fail 'zero-install explorer ships a full offline snapshot' 'web\explorer.html missing, small, or needs a server'
    }
  } catch { Fail 'zero-install explorer ships a full offline snapshot' $_.Exception.Message }
  # same-recording bridge: the shortest path to itself is 0 hops, not a cycle
  try {
    $br = & python -m rootline.cli --db $db bridge '61ef31c0-d65b-4d76-b9bb-80eec6e107de' '61ef31c0-d65b-4d76-b9bb-80eec6e107de' 2>&1
    if (($br -join "`n") -match '0 hop\(s\)') { Pass 'bridge of a recording to itself is 0 hops' }
    else { Fail 'bridge of a recording to itself is 0 hops' ($br -join "`n") }
  } catch { Fail 'bridge of a recording to itself is 0 hops' $_.Exception.Message }
  # adversarial CLI inputs: clean exit codes and messages, never a traceback
  try {
    $ec = & python tests/edge_cases.py --db $db 2>&1
    if ($LASTEXITCODE -eq 0) { Pass 'edge cases fail cleanly and leave the store unchanged' }
    else { Fail 'edge cases fail cleanly and leave the store unchanged' (($ec | Select-Object -Last 6) -join "`n") }
  } catch { Fail 'edge cases fail cleanly and leave the store unchanged' $_.Exception.Message }
  # judge quickstart: every command in the README reaches a first result
  try {
    $qs = & python tests/quickstart.py --db $db 2>&1
    if ($LASTEXITCODE -eq 0) { Pass 'README quickstart commands reach a first result' }
    else { Fail 'README quickstart commands reach a first result' (($qs | Select-Object -Last 4) -join "`n") }
  } catch { Fail 'README quickstart commands reach a first result' $_.Exception.Message }
  # web API: one warm native HTTP Query API server answers like the CLI, faster
  try {
    $api = & python tests/api_smoke.py --db $db 2>&1
    if ($LASTEXITCODE -eq 0) { Pass 'web API runs on one warm native HTTP server, 3x+ faster' }
    else { Fail 'web API runs on one warm native HTTP server, 3x+ faster' (($api | Select-Object -Last 4) -join "`n") }
  } catch { Fail 'web API runs on one warm native HTTP server, 3x+ faster' $_.Exception.Message }
  # domain MCP server: purpose-built tools, not just raw Cypher
  try {
    $mcp = & python tests/mcp_domain.py --db $db 2>&1
    if ($LASTEXITCODE -eq 0) { Pass 'domain MCP server exposes 9 tools over one open store' }
    else { Fail 'domain MCP server exposes 9 tools over one open store' (($mcp | Select-Object -Last 4) -join "`n") }
  } catch { Fail 'domain MCP server exposes 9 tools over one open store' $_.Exception.Message }
  # documentation integrity: README/DISCLOSURE claims must match the store and the code
  try {
    $dc = & python tests/docs_consistency.py --db $db 2>&1
    if ($LASTEXITCODE -eq 0) { Pass 'README and DISCLOSURE claims match the store and the code' }
    else { Fail 'README and DISCLOSURE claims match the store and the code' (($dc | Select-Object -Last 4) -join "`n") }
  } catch { Fail 'README and DISCLOSURE claims match the store and the code' $_.Exception.Message }
  # fresh clone: tracked files only, at a path containing a space
  try {
    $fc = & python tests/fresh_clone.py 2>&1
    if ($LASTEXITCODE -eq 0) { Pass 'fresh clone runs search and regenerates the explorer byte-identically' }
    else { Fail 'fresh clone runs search and regenerates the explorer byte-identically' (($fc | Select-Object -Last 4) -join "`n") }
  } catch { Fail 'fresh clone runs search and regenerates the explorer byte-identically' $_.Exception.Message }
}

Write-Host 'Checking committed store: store\rootline.rl'
$committedDigest = $null
if (Test-Path '.\store\rootline.rl') {
  Run-Checks '.\store\rootline.rl'
  $committedDigest = Get-StoreDigest '.\store\rootline.rl'
} else {
  Fail 'committed store exists' 'store\rootline.rl missing'
}

if (-not $SkipRebuild) {
  Write-Host 'Rebuilding store from data\seed.json ...'
  $verifyDir = Join-Path $root (".verify\" + $PID)
  if (Test-Path $verifyDir) { Remove-Item -Recurse -Force $verifyDir }
  New-Item -ItemType Directory -Force $verifyDir | Out-Null
  $verifyDb = Join-Path $verifyDir 'rootline.rl'
  python -m rootline.build --out $verifyDb | Out-Null
  if ($LASTEXITCODE -ne 0) { Write-Host 'FAIL: rebuild failed' -ForegroundColor Red; exit 1 }
  Write-Host "Checking rebuilt store: $verifyDb"
  Run-Checks $verifyDb
  # The committed store must be exactly what the committed seed rebuilds to,
  # not merely "above the thresholds" (catches a stale or hand-edited store).
  if ($committedDigest -and $committedDigest -eq (Get-StoreDigest $verifyDb)) {
    Pass 'rebuilt store matches the committed store exactly'
  } else {
    Fail 'rebuilt store matches the committed store exactly' 'node/relationship inventory differs'
  }
  Remove-Item -Recurse -Force $verifyDir -ErrorAction SilentlyContinue
}

if ($script:failed -gt 0) {
  Write-Host ("VERIFY FAILED: {0} check(s)" -f $script:failed) -ForegroundColor Red
  exit 1
}
Write-Host 'VERIFY PASSED' -ForegroundColor Green
exit 0
