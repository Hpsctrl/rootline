# Rootline

> The family tree of every song - one Relate file, offline.

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-blue.svg)
![Relate](https://img.shields.io/badge/Relate%20by%20Neo4j-v1.5.0%20tested-16766d.svg)
![Offline](https://img.shields.io/badge/Works-offline%20%7C%20no%20API%20key-success.svg)
![Data: MusicBrainz](https://img.shields.io/badge/Data-MusicBrainz%20CC0%20%2F%20CC%20BY--NC--SA-informational.svg)

> **Result in 10 seconds:** start at the Winstons' 1969 "Amen, Brother" and follow
> **3 sample links** to a modern hit; ask who is credited behind a crowded sample and
> the unknowns shrink from **30 to 12** with one more hop - from the recording to the
> underlying song. Hybrid search rescues **3 of 16** lookups BM25 alone misses
> (13/16 -> 16/16); accent-folded search finds Beyoncé from "beyonce", and a
> filtered vector search over the **13** influential originals returns the real
> "Amen, Brother" first where unfiltered search ranks its near-duplicate first
> (hit@1 **4/10 -> 10/10**). Every number below is reproduced by `verify.ps1` and the tests.

![Rootline web UI: lineage tree with roots on the left and legacy on the right](web/screenshot.png)

```mermaid
flowchart LR
  A["Amen, Brother<br/>The Winstons, 1969"] -- sampled by --> B["Bust That Groove"]
  B -- sampled by --> C["Afro Connections at a Hi 5<br/>(In the Eyes of the Hoodlum)"]
  C -- sampled by --> D["A to G"]
  T["Think (About It)"] --- X["IS MASHCORE A GOOD WAY<br/>TO GET LAID???"] --- A
```

## Try it in 60 seconds - no installation, no server

1. **Double-click `web/explorer.html`** (after cloning the repo). One self-contained
   file, embedded graph snapshot: it opens on the "Blow My Speakers Up" clearance
   story (39 sources, unknowns **30 -> 12**). Click the three **beats** in the header -
   clearance, the **3-hop chain** from Amen, Brother to a modern hit (animated hop by
   hop), and the **bridge** (2 hops) - or type `amne brother`: the typo still finds
   Amen, Brother, because search is ranked and typo-tolerant (the literal scan finds
   nothing). Click a song: the amber animated path is its root chain, and every node
   of the drawing is shown (the demo clearance draws **33 -> 40** nodes with one
   click, nothing silently omitted). The URL hash always holds the current view
   (`#song=...&a=...&b=...&q=...`), so any view can be bookmarked or shared. Then
   **Set A** / **Set B** for a bridge; a song name such as `hallelujah` also lists
   the Work and every version in the snapshot. Works from `file://` - no server, no
   `relate` CLI, no network, no CDN.
2. Regenerate that snapshot from the live store any time:
   `python -m rootline.export_explorer` (measured: 1,502,264 bytes in ~1.6 s).
   `python tests/explorer_smoke.py` proves the snapshot is complete, the tree
   renders real titles with its root path highlighted, and the in-browser
   answers match the live server. `python bench/explorer_search.py` runs the
   same 13 clearance lookups in Node against the shipped page: literal token
   scan **9/13** vs ranked **13/13** hit@3 (median 22.4 ms per query over the
   8,543 embedded recordings); `python bench/explorer_ux.py` measures the beats
   and deep links: **33 -> 40** drawn nodes (7 no longer hidden), **3** chain
   hops, **4** state fields round-tripping through the URL hash.
3. The full app (ranked BM25 + native-vector hybrid search, what-if transactions):
   `relate --version`, `python -m rootline.demo`, `python server.py` - see
   Quickstart below.

Every song stands on older songs: a drum break, a cover, a remix. Rootline is a
local music-lineage explorer built on [Relate by Neo4j](https://relatedb.ai).
Search a track to explore its recorded samples, the songs that sampled it,
versions of the same work, and the shortest sample path between two recordings.
Search is ranked and typo-tolerant: two native Relate BM25 full-text indexes
mean "funky drummer part 1" and even "funky drumer" find the recording without
remembering the comma. Two native vector indexes over deterministic offline
fingerprints add a hybrid path that rescues two-edit typos and split compound
words BM25 cannot rank ("the pay back" -> **The Payback**), and one Cypher
statement returns the hit *plus* its upstream lineage. For clearance research,
see both sides of a sample: the
artist credits on the source recordings (master side) and, one hop further,
the underlying songs those recordings perform (composition side), plus where
both are missing.

Everything runs from one committed Relate store. After installation, there is
no database server, no API key and no internet connection required. The web UI
uses a small server bound to localhost.

## Devpost README template

### Pitch
The family tree of every song. Rootline turns a single Relate file into a
searchable sample lineage: roots, covers, bridges and a two-sided clearance
report for any recording in the store.

### Use case
A video editor deciding whether a track is safe to use traces what it sampled -
who is credited on the recording (master side) and which underlying song it
performs (composition side) - and sees exactly what is still unknown.

### How it uses Relate
- **Mode:** single file (`store/rootline.rl`), queried by the CLI and a
  localhost server, plus a static offline snapshot export.
- **Why this mode:** the whole graph travels as one committed file - no server
  to install, no account, no key; a judge runs it offline, and the same file
  also serves read-only agent context over Relate's MCP server.
- **What the graph models:** `(:Recording)` nodes linked by `[:SAMPLES]`
  (borrower -> source) and other derivation edges, `[:BY]` to `(:Artist)`, and
  `[:PERFORMED_WORK]` to the underlying `(:Work)` where covers of one song meet.

### Setup and run
Double-click `web/explorer.html` (nothing to install), or the 3-command
Quickstart below: `relate --version`, `python -m rootline.demo`,
`python server.py`.

### Where the data lives
`store/rootline.rl` (29,372,416 bytes, committed), built from the committed
seed `data/seed.json` (MusicBrainz metadata; the one-time crawler
`data/seed_musicbrainz.py` is kept for provenance). `web/explorer.html`
embeds a snapshot exported from that store by
`python -m rootline.export_explorer`.

### Disclosure
See [DISCLOSURE.md](DISCLOSURE.md). Code MIT; MusicBrainz data CC0 / CC BY-NC-SA.
No earlier owner code is reused; an AI coding agent assisted under the owner's
direction, and no AI model runs in the product.

## Judge FAQ

- **Why a graph, not a table?** "Everything upstream within 8 samples, then one
  hop to the song" is a variable-length traversal with an aggregate at the end.
  In Cypher that is `[:SAMPLES*1..8]->(:Recording)-[:PERFORMED_WORK]->(:Work)`;
  measured against SQLite recursive CTEs and Python BFS it answers the same
  five questions with 5 lines of Cypher vs 31 of SQL (`bench/compare.py`,
  `BENCHMARKS.md`) - and a flat single-hop lookup misses 7 transitive sources.
- **Why Relate's hybrid search?** BM25 matches words; native vector indexes over
  offline character-ngram fingerprints (no model, no download) rescue split
  compounds and two-edit typos, ranked by the engine's own cosine inside one
  Cypher statement: 13/16 -> 16/16 hit@3 (`bench/hybrid_search.py`).
- **Is this a legal clearance determination?** No. Credits and songs in this
  store are research leads, not rights-holder information or permission.
- **My song is not in the store?** The seed covers 8,543 recordings around real
  sample chains. Search returns no match in the static explorer (substring) or
  ranked empty results in the app - never a fabricated answer. Rebuild or extend
  via `data/seed_musicbrainz.py` + `python -m rootline.build`.
- **How do I check a number myself?** `powershell -ExecutionPolicy Bypass -File .\verify.ps1`
  (36 checks on the committed store + a fresh rebuild) or `python tests/explorer_smoke.py`
  for the offline snapshot.

## Honest limits

- **This is clearance research, not a clearance determination.** Credits and
  songs are what this store records; they are not rights-holder information or
  permission.
- **The store is a subset:** 8,543 recordings, 458 works and 1,194 artists
  around real sample chains - not all of MusicBrainz. A search that finds
  nothing says nothing about a song's absence from the world; extend the seed
  and rebuild.
- **The offline explorer is a demo snapshot:** ranked search, lineage,
  clearance and bridge are recomputed in the browser over the embedded edges,
  while the engine-side BM25/vector search, transactions and MCP live in the
  full app.
- **MusicBrainz sample data is community-maintained** and can be incomplete or
  wrong; a bridge exists only within the stored graph (12-hop bound).
- **The scale claim is bounded:** the benchmark shows sublinear engine time to
  10x (101,950 nodes), not a claim about millions of nodes.

## Quickstart (3 commands after installation)

Requirements: Python 3.10+ (`python3` where applicable) and the `relate` CLI
on PATH. Tested with Relate v1.5.0 on Windows. No pip packages.

Install Relate if needed using its official installer:

```powershell
# Windows
powershell -ExecutionPolicy ByPass -c "irm https://relatedb.ai/install.ps1 | iex"
```

```sh
# macOS / Linux
curl -sSfL https://relatedb.ai/install.sh | bash
```

Open a new terminal after installation so the updated PATH is loaded. From
this repo's root, run:

```sh
relate --version
python -m rootline.demo
python server.py
```

Open [Rootline on localhost](http://127.0.0.1:8765); stop the local server
with Ctrl+C when finished. The demo and verification work without starting
the server.

Prefer the terminal?

```powershell
python -m rootline.cli search "hallelujah"
python -m rootline.cli search "the pay back" --hybrid
python -m rootline.cli connected "blw my speakers up"
python -m rootline.cli dossier bccaafb3-83a7-406e-aaf7-a03408122e3c
python -m rootline.cli roots <recording-id>
python -m rootline.cli story
```

## The committed store

`store/rootline.rl` - **single-file storage mode**, committed to this repo.
29,372,416 bytes; 10,195 nodes (8,543 Recording, 1,194 Artist, 458 Work) and
14,258 relationships (1,252 SAMPLES, 2,272 MASHUP_OF, 724 DJ_MIX_OF,
559 REMIX_OF, 73 EDIT_OF, 4,901 PERFORMED_WORK, 4,477 BY). Seed data generated
2026-12-11 from MusicBrainz (see `docs/seed_notes.md`). The file grew from
5.5 MB to 27.3 MB when the native vector indexes were added: all 10,195 nodes
carry a 64-float fingerprint, searched by the engine, not by Python. It grew
to 29.4 MB with a second, filterable Recording vector index over three
graph-derived properties (`sampled_count`, `has_work`, `credited`) computed
by the builder from the seed edges - see "Deep native capabilities" below.

Inspect it yourself (outputs from the committed store on 2026-12-11):

```powershell
relate info --database store/rootline.rl
```

```
layout: .rl bundle
superblock version: 1
codec: parquet
format version: 5
checkpoint LSN: 99
commit timestamp: 99
total bytes: 29372416
wal segments past checkpoint: 1
nodes (at checkpoint LSN 99): 10195
relationships (at checkpoint LSN 99): 14258
indexes: 10
  artist_id: :Artist(id)
  artist_name: :Artist(name)
  artist_vec: :Artist(vec)
  recording_id: :Recording(id)
  recording_title: :Recording(title)
  recording_vec: :Recording(vec)
  recording_vec_infl: :Recording(vec)
  work_id: :Work(id)
  work_title: :Work(title)
  work_vec: :Work(vec)
constraints: 0
```

```powershell
relate query "MATCH (n) RETURN labels(n)[0] AS label, count(*) AS n ORDER BY label" --database store/rootline.rl --mode table
```

```
+-------------+------+
| label       | n    |
+-------------+------+
| "Artist"    | 1194 |
| "Recording" | 8543 |
| "Work"      | 458  |
+-------------+------+
```

## Schema

```mermaid
graph LR
  R1["Recording<br/>id, title, first_release, sampled_count,<br/>has_work, credited, vec"] -- SAMPLES --> R2["Recording"]
  R1 -- REMIX_OF / MASHUP_OF / EDIT_OF --> R3["Recording"]
  R1 -- BY --> A["Artist<br/>id, name"]
  R1 -- PERFORMED_WORK --> W["Work<br/>id, title"]
  R4["Recording"] -- PERFORMED_WORK --> W
```

- `(:Recording)` - one recording (a performance), with title and first release date,
  plus three graph-derived properties computed by the builder from the seed edges:
  `sampled_count` (how many recordings sample it), `has_work` (links to a Work) and
  `credited` (has an artist credit). They are the filterable properties of the
  `recording_vec_infl` vector index.
- `(:Artist)` - a performer credit.
- `(:Work)` - the underlying song; covers of the same song meet here.
- `[:SAMPLES]` - A samples B. The backbone of the lineage.
- `[:REMIX_OF]`, `[:MASHUP_OF]`, `[:EDIT_OF]`, `[:DJ_MIX_OF]`, `[:MEDLEY_OF]` - other derivation types.
- `[:BY]` - recording -> performer.
- `[:PERFORMED_WORK]` - recording -> the song it is a version of.

Indexes: range indexes on `:Recording(id)`, `:Artist(id)` and `:Work(id)`;
native full-text (BM25) indexes on `:Recording(title)`, `:Artist(name)` and
`:Work(title)`, all created with the `standard-folding` analyzer so accents
fold to ASCII (see below); native vector indexes on `:Recording(vec)`,
`:Artist(vec)` and `:Work(vec)` for hybrid search across all three layers;
and `recording_vec_infl`, a second Recording vector index with
`WITH [r.sampled_count, r.has_work, r.credited]` for filtered search.
See `docs/schema.cypher`.

## Search: ranked and typo-tolerant, in the engine

The search box and `python -m rootline.cli search` use Relate's `SEARCH`
clause over two BM25 full-text indexes. One Cypher statement fuses exact title
matches, exact artist matches, and one-edit fuzzy matches from both indexes.
Literal matches rank above fuzzy ones, and nothing is faked in Python: no
embeddings and no API keys. The core clause (the shipped query fuses four
branches - exact title, exact artist, fuzzy title, fuzzy artist):

```cypher
MATCH (r:Recording)
SEARCH r IN (FULLTEXT INDEX recording_title FOR $q LIMIT $limit) SCORE AS score
OPTIONAL MATCH (r)-[:BY]->(a:Artist)
RETURN r.id AS id, r.title AS title, a.name AS artist, score
ORDER BY score DESC, title
```

Punctuation and word order no longer matter, and a one-edit typo still gets
there. Real terminal runs against the committed store:

```text
$ python -m rootline.cli search "funky drummer part 1" --limit 3
  Funky Drummer, Part 1  -  James Brown  [1970-03]  85b53d67-...
  Funky Drummer, Part 2  -  James Brown  [1970-03]  180df41f-...
  Funky Drummer (Pt.1)  -  James Brown  [2020-06-26]  50170baf-...

$ python -m rootline.cli search "funky drummer part 1" --limit 3 --scan
Nothing found.

$ python -m rootline.cli search "amne brother" --limit 3
  Amen, Brother  -  The Winstons  [1969]  61ef31c0-...
  ...
```

`bench/search_scan.py` asks 13 realistic clearance lookups both ways (hit@3 =
the expected title or artist in the first three rows). Measured 2026-12-11 on
the committed store, median of 5 runs:

| search path | hit@3 | median CLI wall | PROFILE for "amen brother" |
|---|---:|---:|---|
| `CONTAINS` scan (before) | 6/13 | 182.7 ms | `NodeByLabelScan`, 17,086 node reads, 21,563 db hits |
| BM25 full-text (now) | **13/13** | 186.1 ms | `CallSubquery` + `SEARCH`, 78 node reads, 104 db hits |

The full-text path answers seven lookups the scan cannot: punctuation-free
titles ("amen brother", "think about it", "funky drummer part 1"), one-edit
typos ("funky drumer", "think abuot it", "amne brother"), and reordered words
("brother amen"). It does so at the same CLI wall time, because process start
and opening the `.rl` file dominate. The title branch reads 8 nodes for 8
results instead of scanning 8,543 recordings. Reproduce with
`python bench/search_scan.py`.

## Hybrid search: native vectors, ranked inside Relate

BM25 matches words; a two-edit typo or a split compound word can leave it with
nothing to rank. Rootline's **hybrid** path adds two native Relate vector
indexes over a 64-dimensional fingerprint. The fingerprint is a signed hash of
the title's (or artist's) character 2/3/4-grams computed locally by
`rootline/fingerprint.py` from the committed seed - **no model, download, API
key or network**. The same function hashes a user's query at runtime.

One Cypher statement runs six native index searches in a `CALL () { ... UNION
ALL ... }` subquery - literal and one-edit-fuzzy BM25 on each of the two text
indexes, plus a `VECTOR INDEX ... SEARCH` on each of the two vector indexes -
dedupes the candidate ids, then scores every candidate with Relate's own
`vector.similarity.cosine` function. Ranking happens in the engine; Python only
supplies the query string and its fingerprint:

```cypher
// six branches, abbreviated: two shown here
CALL () {
  MATCH (r:Recording)
  SEARCH r IN (FULLTEXT INDEX recording_title FOR $q LIMIT $k) SCORE AS score
  RETURN r.id AS id
  UNION ALL
  MATCH (r:Recording)
  SEARCH r IN (VECTOR INDEX recording_vec FOR $v LIMIT $k) SCORE AS score
  RETURN r.id AS id
  // ... fuzzy title, literal/fuzzy artist, vector artist
}
WITH DISTINCT id
MATCH (r:Recording {id: id})
OPTIONAL MATCH (r)-[:BY]->(a:Artist)
WITH r, a, vector.similarity.cosine(r.vec, $v) AS sim,
     CASE WHEN a IS NULL THEN 0.0 ELSE vector.similarity.cosine(a.vec, $v) END AS asim
RETURN r.id AS id, r.title AS title,
       CASE WHEN asim > sim THEN asim ELSE sim END AS score
ORDER BY score DESC, title
LIMIT $limit
```

The full statement is `queries.HYBRID_SEARCH`; `PROFILE` reports
`VectorScanMatrix: 2` for its two native vector scans. Real terminal runs
against the committed store:

```text
$ python -m rootline.cli search "the pay back" --limit 3
  Back in Black  -  AC/DC
  Back 2 Back  -  ...
  Back Together  -  ...

$ python -m rootline.cli search "the pay back" --hybrid --limit 3
  The Payback  -  James Brown  [2002-11-16]  05f2f17a-...
  The Payback  -  Prince        [?]          096a50ea-...
  The Payback  -  James Brown  [2000]        106bab1c-...
  (hybrid mode: BM25 + native vector, engine-side cosine re-rank)

$ python -m rootline.cli search "hallejah" --limit 3
Nothing found.

$ python -m rootline.cli search "hallejah" --hybrid --limit 3
  Hallejujah  -  Brandi Carlile  [2004]
  Hallejujah  -  Jeff Buckley
  Hallelujah  -  Leonard Cohen   [2019-08-02]
```

`bench/hybrid_search.py` runs 16 realistic lookups both ways (the 13 above plus
three hard forms). Measured 2026-12-11 on the committed store, median of five
CLI runs:

| search path | hit@3 | median CLI wall | PROFILE evidence |
|---|---:|---:|---|
| BM25 full-text only | 13/16 | 340.2 ms | text `SEARCH` branches only |
| native hybrid (BM25 + vectors) | **16/16** | 351.5 ms | `VectorScanMatrix: 2`, 571 db hits |

The hybrid path answers three lookups BM25 misses: the split compound
"the pay back" -> The Payback, the two-edit typo "hallejah" -> Hallelujah, and
the missing letter "hale lujah" -> Hallelujah. It costs about 11 ms more wall
time per query. Reproduce with `python bench/hybrid_search.py`.

**Connected context in one statement.** `queries.HYBRID_CONNECTED` takes those
hybrid hits and expands each into its upstream lineage - up to four `SAMPLES`
hops - in the same Cypher statement. This is retrieval *with* connected
context, not a second round trip:

```text
$ python -m rootline.cli connected "blw my speakers up" --limit 1
  Blow My Speakers Up  -  ?  [2019-12-28]  similarity 0.938
    upstream: 39 source(s) - In My Place, Gimme the Loot, Scenario
```

The web UI exposes the same path through `/api/search?...&hybrid=1` and
`/api/connected`. `verify.ps1` asserts the vector indexes, the rescue, the
connected lineage and the native vector plan on both the committed and the
rebuilt store.

## Song search: one title, the whole family

A recording search finds one performance at a time; the Work node is the
underlying song every cover shares, and it used to be reachable only by an id.
`python -m rootline.cli works "hallelujah"` now searches the third native
full-text index, `work_title`, fused with a Work vector index in one Cypher
statement, and reports each song's version and artist counts:

```text
$ python -m rootline.cli works hallelujah --limit 1
  Hallelujah  -  100 version(s), 74 artist(s)  [9d0296b2-...]
    e.g. Jeff Peterson, Eddie King, Allison Crowe, Damien Rice
```

`versions <work-id>` then lists the recordings behind that count, and the web
UI shows the same section under any search (`/api/songs`, `/api/versions`).
`bench/work_search.py` runs 12 real song lookups both ways (hit@3 = the
expected Work title in the first three rows), median of five CLI runs:

| Work search path | hit@3 | median CLI wall | PROFILE evidence |
|---|---:|---:|---|
| BM25 full-text only | 9/12 | 260.1 ms | text `SEARCH` branch only |
| native hybrid (BM25 + Work vector) | **12/12** | 268.6 ms | `VectorScanMatrix: 1` |

The hybrid path rescues the split compound "pay back" -> The Payback and the
typos "halleluja" / "wonderwal". Reproduce with `python bench/work_search.py`.

## Deep native capabilities: accent folding and filtered vector search

Two more native Relate features the store now uses directly - both measured
by `bench/filtered_search.py` against the committed store.

**Accent folding.** The three full-text indexes are created with
`` OPTIONS {indexConfig: {`fulltext.analyzer`: 'standard-folding'}} ``, which
folds stored words and query terms to ASCII (diacritics drop). A judge typing
without accents now finds the accented record; the old `CONTAINS` scan (and
an unfolded index) find nothing:

```text
$ python -m rootline.cli search "beyonce" --limit 1
  Crazy in Love  -  Beyoncé  [2003]  ...
$ python -m rootline.cli search "beyonce" --scan --limit 1
Nothing found.
```

| query (no diacritics) | CONTAINS scan | folded BM25 |
|---|---:|---:|
| `jurgens` -> Udo Jürgens | miss | HIT |
| `celeste` -> Marina Céleste | miss | HIT |
| `beyonce` -> Beyoncé | miss | HIT |
| `senales` -> …Señales… | miss | HIT |

**Filtered vector search (influential originals).** `recording_vec_infl`
declares `WITH [r.sampled_count, r.has_work, r.credited]`, so a `WHERE`
inside `SEARCH` filters *before* ranking and `LIMIT` - the engine never
ranks the 8,530 non-influential recordings. Only **13 of 8,543** recordings
are sampled 10+ times. Unfiltered vector search ranks near-duplicate titles
first ("Amen Brother", a different recording, over "Amen, Brother" -
50 direct samples); the filtered statement returns the original:

```text
$ python -m rootline.cli search "amen brother" --influential --limit 1
  Amen, Brother  -  The Winstons  [1969]  61ef31c0-...
```

```cypher
MATCH (r:Recording)
SEARCH r IN (VECTOR INDEX recording_vec_infl FOR $v
             WHERE r.sampled_count >= $min_sampled LIMIT $k) SCORE AS score
...
```

`bench/filtered_search.py` (median of five runs): on ten lookups whose
targets are influential originals, hit@1 goes **4/10 unfiltered -> 10/10
filtered** (hit@3 7/10 -> 10/10; ~289 ms vs ~304 ms median wall). The filter
is a lens, not a replacement: on controls whose targets are not influential
("blw my speakers up", "uptown funk") filtered search misses at hit@3 while
unfiltered hits - measured, not hidden. Threshold is a CLI parameter
(`--min-sampled`; >=3 admits 83 recordings). `PROFILE` shows
`VectorScanMatrix` for the filtered statement, and `verify.ps1` asserts both
rescues. Reproduce with `python bench/filtered_search.py`.

## Provenance dossier: seven connected questions, one statement

`python -m rootline.cli dossier <recording-id>` prints a clearance card - upstream
sources, credited artists, underlying songs, roots, downstream reach,
uncredited sources, deepest chain and a few names - from **one** Relate
statement. It uses two native features the rest of the app did not need before:
subquery expressions (`COUNT { ... }`, `COLLECT { ... }`) and a scoped `CALL (r) { ... }`
subquery. Each subquery is correlated on the outer recording, so no branch
multiplies another branch's rows:

```cypher
MATCH (r:Recording {id: $id})
CALL (r) { MATCH p = (r)-[:SAMPLES*1..8]->(:Recording) RETURN max(length(p)) AS deepest }
OPTIONAL MATCH (r)-[:BY]->(artist:Artist)
WITH r, deepest, collect(DISTINCT artist.name) AS artist_names
RETURN r.title AS title, artist_names[0] AS artist,
       COUNT { MATCH (r)-[:SAMPLES*1..8]->(s:Recording) RETURN DISTINCT s } AS sources,
       COUNT { MATCH (r)-[:SAMPLES*1..8]->(:Recording)-[:PERFORMED_WORK]->(w:Work)
               RETURN DISTINCT w } AS songs,
       COLLECT { MATCH (r)-[:SAMPLES*1..8]->(s:Recording)
                 RETURN DISTINCT s.title ORDER BY s.title LIMIT 5 } AS top_sources
```

`bench/dossier.py` runs the same seven answers both ways on the committed store
(seven separate aggregate statements vs the one dossier), asserts every number
is identical, and measures (median of three runs, CLI):

| recording | 7 statements | 1 dossier | engine before | engine after |
|---|---:|---:|---:|---:|
| Blow My Speakers Up | 1,980 ms | 304 ms | 23.2 ms | 18.3 ms |
| Amen, Brother | 1,996 ms | 306 ms | 21.7 ms | 16.8 ms |
| Think (About It) | 2,017 ms | 304 ms | 21.8 ms | 18.0 ms |

Round trips per recording: **7 -> 1**; median wall **1,996 ms -> 304 ms
(6.6x)**, and the single plan is also cheaper in engine time. `verify.ps1`
asserts the dossier returns 39 sources / 8 artists / 27 songs / 12 uncredited
sources / a 2-hop deepest chain, and `bench/dossier.py` asserts all seven
fields equal the multi-statement path. Reproduce with `python bench/dossier.py`.

## Ghosts: the unknowns, named and queued

The dossier *counts* sources with neither an artist credit nor a song - for
"Blow My Speakers Up", 12 - but a count is not actionable. `python -m
rootline.cli ghost <id>` explains every upstream source with one statement
(`queries.UPSTREAM_EVIDENCE`: shortest hops, direct sampled count, and
has-artist / has-song evidence flags) and names the ghosts as a research
queue, most-sampled first - resolving a ghost that 2 recordings sample helps
every one of them:

```text
$ python -m rootline.cli ghost bccaafb3-83a7-406e-aaf7-a03408122e3c
Blow My Speakers Up: 39 upstream source(s) explained
    credited + song ........ 9
    artist only ............ 0
    song only .............. 18
    GHOSTS (neither) ....... 12
    research queue (most-sampled ghost first):
     1. Get Nekkid  (2 hop(s), sampled 2x)  e8c7a773-...
     2. Vans  (2 hop(s), sampled 2x)  16a535dc-...
     ...
```

`bench/ghost.py` proves the partition exact on three anchors against the
dossier (categories sum to its source count; ghosts equal its
unknown_sources): Blow My Speakers Up 39 = 9 + 0 + 18 + **12 ghosts**, This
Is the Remix 45 sources with **36 ghosts** (top: Let the Beat Hit 'Em),
Get It Get It 37 with **11 ghosts** (top: Bottom of the Map, sampled 3x) -
**59 ghosts named** across the three, where the clearance card named 0;
one statement per anchor, median CLI wall **293 ms**. A recording with no
upstream sources (e.g. Amen, Brother) honestly reports 0 ghosts. Reproduce
with `python bench/ghost.py`; `verify.ps1` asserts the queue's top ghost.

## Example queries and real output

All outputs below are literal runs against the committed store on 2026-12-11.

Run the multi-hop source count directly in Relate (up to 8 `SAMPLES` hops):

```sh
relate query 'MATCH (:Recording {id: $id})-[:SAMPLES*1..8]->(s:Recording) RETURN count(DISTINCT s) AS sources' --database store/rootline.rl --read-only --mode table --param id=bccaafb3-83a7-406e-aaf7-a03408122e3c
```

```
+---------+
| sources |
+---------+
| 39      |
+---------+
```

Most-sampled recordings (`python -m rootline.cli top --limit 3`):

```
  Think (About It)                         91 descendant(s)
  Amen, Brother                            50 descendant(s)
  Funky Drummer, Part 1                     21 descendant(s)
```

Sample roots of the heaviest borrower in the store: every chain from
"This Is the Remix" back to a recording that sampled nothing
(`python -m rootline.cli roots 05a40e9f-080d-424b-b8ba-689818b223d5`):

```
  root: Amen, Brother  (2 hops)
    Amen, Brother -> Straight Outta Compton -> This Is the Remix
  root: Burn Rubber (Why You Wanna Hurt Me)  (2 hops)
    Burn Rubber (Why You Wanna Hurt Me) -> Straight Outta Compton -> This Is the Remix
  root: Get Me Back on Time, Engine Number 9  (2 hops)
    Get Me Back on Time, Engine Number 9 -> Straight Outta Compton -> This Is the Remix
```

Shortest sample path between two songs (Cypher `ALL SHORTEST`):

```
$ python -m rootline.cli bridge 627d6732-e616-41d8-86cd-69d97c2c4d1d 61ef31c0-d65b-4d76-b9bb-80eec6e107de
  2 hop(s): Think (About It)  ~  IS MASHCORE A GOOD WAY TO GET LAID???  ~  Amen, Brother
```

**Who is credited, and what is missing?** "Blow My Speakers Up" reaches
39 upstream recordings. In this store, 9 of them have an artist credit and
30 do not. Open [the clearance example](http://127.0.0.1:8765/?recording=bccaafb3-83a7-406e-aaf7-a03408122e3c&tab=clearance)
after starting Rootline, expand **James Brown**, and follow either of the two
credited recordings: *Funky Drummer* or *The Payback*. This is research, not
a determination of rights or permission.

**Both sides of a sample.** Clearing a sample involves the recording and the
song it performs. Rootline takes one more hop from each upstream recording to
its `Work` (`[:SAMPLES*1..8]->(:Recording)-[:PERFORMED_WORK]->(:Work)`): 27 of the
39 sources lead to 27 distinct songs, so the sources with **neither** an
artist credit nor a song drop from 30 to **12**. The report also shows how many
recorded versions of each song the store holds. For example, *The Payback* has 85.

```
$ python -m rootline.cli clearance bccaafb3-83a7-406e-aaf7-a03408122e3c --list
  upstream source recordings: 39
  distinct credited artists: 8
  sources without an artist credit in this store: 30
  one hop further - sources linked to an underlying song (Work): 27 (27 distinct songs)
  sources with neither an artist credit nor a song: 12
  upstream artists (credited source recordings):
    James Brown (2)
    Daft Punk (1)
    Kendrick Lamar (1)
    Kesha (1)
    LMFAO (1)
    Mark Ronson (1)
    Taylor Swift (1)
    The Winstons (1)
  upstream songs (recorded versions in this store):
    Shake It Off (86)
    The Payback (85)
    Party Rock Anthem (77)
    ... (27 songs in total)
  Credits are research leads, not rights-holder information or permission.
```

The store holds song titles (MusicBrainz works) only, not writers or publishers.

Covers meet at one Work node: the "Hallelujah" work has 100 recordings in
the store; `python -m rootline.cli family <id>` lists the other versions
of the same song.

## Graph necessity, measured

`bench/compare.py` asks the same five lineage questions over the committed
store and two baselines loaded from the committed seed: SQLite recursive CTEs
and Python traversal. It exits non-zero if any answer differs. Measured
2026-12-11 (median of 5 runs):

| question | Relate CLI wall ms | Relate engine ms | SQLite ms | Python ms | answer |
|---|---:|---:|---:|---:|---:|
| upstream source recordings of A | 284.7 | 3.0 | 0.1 | 0.0 | 45 |
| root recordings of A | 287.8 | 3.1 | 0.1 | 0.0 | 44 |
| shortest sample path A..C (hops) | 290.3 | 3.0 | 18.2 | 0.0 | 2 |
| shared ancestors of A and C | 289.6 | 3.4 | 0.4 | 0.0 | 8 |
| distinct artists upstream of A | 331.9 | 42.3 | 1.2 | 0.0 | 2 |

The CLI wall time includes process startup and opening the `.rl` file. SQLite
and Python timings exclude loading the seed; `0.0` is rounded. This is an
expressiveness comparison, not a speed claim. For example, the SQLite shortest
path query spells out both directions of the edges, step-by-step reachability
and the hop minimum, while `ALL SHORTEST` names the traversal directly in Cypher.
Reproduce with `python bench/compare.py`.

## Benchmarks: scale, cold start and memory, measured

`python benchmarks/run_benchmarks.py` is the full suite (zero keys, no
network): the graph-vs-flat comparison above plus a 1x/5x/10x scale stress test,
a cold-start measurement, a memory measurement, a warm-vs-cold transport
measurement with concurrency, and the app battery that re-runs the product's
own quality claims. The exact methodology and
every table are in [BENCHMARKS.md](BENCHMARKS.md). Headline numbers from the
2026-12-11 run:

| scale | nodes | store bytes | ingest wall | global 4-hop engine p50 | first query after reopen p50 |
|---:|---:|---:|---:|---:|---:|
| 1x | 10,195 | 29,392,896 | 18.3 s | 17.4 ms | 290.1 ms |
| 5x | 50,975 | 85,635,072 | 77.6 s | 77.9 ms | 1070.8 ms |
| 10x | 101,950 | 109,412,352 | 160.1 s | 169.7 ms | 2081.7 ms |

- Query engine time grows **sublinearly** (9.8x for 10x data on the 4-hop
  closure); an anchored 8-hop clearance query stays at **~3 ms** at every
  scale.
- Reopening a store is the expensive part: `relate info` reads metadata in
  **~21-31 ms** regardless of size, the trivial query itself is **~2.2 ms**, and
  the rest is loading the graph into memory (290.1 -> 2081.7 ms).
- Memory, measured not estimated: at 10x the engine counts **163.7 MB** of
  logical graph and the query process peaks at **190.4 MB**; the
  peak-to-logical ratio falls 3.87 -> 1.35 -> 1.16 as fixed process overhead
  amortizes, while `relate info` peaks at **8.7-9.1 MB** because it never
  opens the graph.
- Warm vs cold (same suite): median **281.5 ms -> 3.45 ms (81.6x)**, the
  warm open paid back after **2 requests**, and the warm server scales
  **309 -> 1,099 req/s** at 1 -> 8 client workers (p95 single-digit ms,
  zero errors) where 8 parallel CLI processes manage **6.5 req/s**.
- The suite also checks correctness at every scale: global answers must scale
  exactly with the data, and the anchored answer must stay 39.
- App battery (same suite, same store): recording search hit@3 **6/13**
  (`CONTAINS` scan) -> **13/13** (BM25) -> **13/13** (hybrid); Work search
  **9/12 -> 12/12**; filtered influential hit@1 **4/10 -> 10/10**; the dossier
  takes **2,072 ms as 7 statements -> 314 ms as 1** (6.6x, identical values);
  **59 ghosts** are named across 3 anchors, each partition exact. Every row is
  gated, so a regression fails the suite.

## Connected context: the same store for AI agents (MCP)

Relate ships an MCP server, so the committed store doubles as read-only
context for any MCP-capable agent. No extra code and no keys:

```sh
relate serve --database :memory: --load store/rootline.rl --mcp stdio
python -m rootline.agent      # keyless MCP client: what an agent sees
python tests/mcp_smoke.py     # asserts the MCP answers, exit 1 on failure
```

**Domain tools, not just raw Cypher.** `python -m rootline.mcp_server` is a
stdlib MCP server that exposes nine purpose-built tools - `search`, `song`,
`clearance`, `bridge`, `lineage`, `roots`, `works`, `versions`, `stats` - so an
agent asks the app's own questions instead of composing Cypher. It holds one
native HTTP Query API process open for the whole session (tool calls are
milliseconds, not a process start), refuses writes by construction, and
`python tests/mcp_domain.py` asserts every answer (search rescues "the pay
back", clearance returns 39 / 8 / 27 / 12, bridge is 2 hops, Hallelujah has 100
versions). Or run it directly:

```sh
python -m rootline.mcp_server --db store/rootline.rl
```

`--load` into `:memory:` serves a read-only copy and releases the file, so a
connected agent never locks the app out (`--read-only` on the file did: writers
got exit 5, `storage locked`). Over MCP (`read_cypher`, `get_schema`), the
app's own Cypher returns the same answers: 39 upstream sources, 8 credited
artists, 9 credited sources, the 2-hop bridge, and a refused `CREATE`. On
2026-12-11, `opencode mcp list` showed `rootline connected`, `verify.ps1`
passed during that connection, and an OpenCode agent wrote its own 8-hop query
and answered 39 sources / 8 artists. Host configs, the transcript and Cypher notes
for agents are in [docs/agents.md](docs/agents.md).

## Web app: one warm native server, measured

`python server.py` used to spawn one `relate query` process per API request, so
every click paid a full process start and store open (~270 ms) before the
engine ran. It now starts **one** `relate serve --http` process that loads the
store into memory once, releases the `.rl` file, and sends each request to
Relate's native HTTP Query API (Neo4j Query API v2 shape:
`POST /db/neo4j/query/v2`). Same Cypher, same answers, one warm graph; serving
the file directly kept it locked, so a judge could not run the what-if (or
`verify.ps1`) while the web app was open - the loaded form frees the file for
writers (asserted by `tests/api_smoke.py`). `--backend cli` keeps the old path,
and the app falls back to it automatically if `serve` cannot start. The child
is bound to a kill-on-close job object, so a hard-killed app never leaves it
locking the store.

`benchmarks/warm.py` (in the one-command suite; standalone predecessor
`bench/api_latency.py`) runs 11 statements both ways on the committed store,
checks row-for-row equality, and reports medians (2026-12-11 Turn 12 full
re-run, 5 runs each):

| query | CLI p50 ms | HTTP p50 ms | HTTP p95 ms | engine execute ms | speedup |
|---|---:|---:|---:|---:|---:|
| song by id | 274.6 | 2.47 | 3.51 | 0.27 | 111.3x |
| clearance summary | 278.7 | 3.02 | 3.43 | 0.63 | 92.3x |
| clearance artists | 276.5 | 2.87 | 3.29 | 0.74 | 96.2x |
| clearance gaps (song side) | 276.5 | 3.45 | 3.72 | 1.22 | 80.1x |
| shortest bridge | 281.5 | 2.60 | 2.99 | 0.35 | 108.2x |
| ancestor paths | 282.3 | 3.48 | 4.01 | 1.06 | 81.1x |
| sample roots | 279.6 | 2.54 | 2.88 | 0.25 | 110.3x |
| most sampled | 291.1 | 6.96 | 7.41 | 6.67 | 41.8x |
| hybrid search | 393.4 | 106.12 | 107.18 | 99.69 | 3.7x |
| work hybrid search | 291.9 | 12.91 | 13.52 | 9.99 | 22.6x |
| filtered influential | 305.6 | 21.27 | 22.12 | 17.04 | 14.4x |

Median across queries: **281.5 ms -> 3.45 ms (81.6x)**. The hybrid row is the
honest floor: 99.69 ms of it is the engine's own six-index search and cosine
re-rank, not transport. Starting the warm server costs p50 **543.8 ms** -
paid back after **2 requests** at the median saving.

Under concurrency (mixed song / clearance / gaps / bridge workload, every
answer checked): the warm server scales **308.7 -> 980.1 -> 1,099.2 req/s**
at 1 / 4 / 8 client workers with p95 latency 4.24 / 5.31 / 9.43 ms and zero
errors or mismatches, while 8 parallel one-shot CLI processes deliver
**6.5 req/s** (p50 latency 1,024.78 ms - eight simultaneous store opens
contend). Reproduce with `python benchmarks/warm.py` or
`python benchmarks/run_benchmarks.py --suite warm`;
`python tests/api_smoke.py` asserts the parity and the 3x threshold in
`verify.ps1`.

## How it works

```
MusicBrainz Web Service
        |  data/seed_musicbrainz.py   (one-time, rate-limited, cached)
        v
   data/seed.json                    (committed: the exact data subset)
        |  rootline/build.py         (batched UNWIND ... CREATE + indexes)
        v
   store/rootline.rl                 (committed Relate store, single file)
        |
        +-- rootline/queries.py -----> rootline/cli.py     (terminal)
        +-- rootline/queries.py -----> server.py + web/index.html (browser)
        +-- rootline/queries.py -----> verify.ps1, tests/smoke.py, bench/compare.py
        +-- relate serve --load ... --mcp stdio -> rootline/agent.py, MCP hosts (read-only)
```

## CLI

| Command | What it does |
|---|---|
| `search <text> [--scan] [--hybrid] [--influential [--min-sampled N]]` | ranked, typo-tolerant search over titles and artists (`--scan` uses the old unranked `CONTAINS` path, `--hybrid` fuses native BM25 and vector indexes with engine-side cosine re-rank, `--influential` runs filtered native vector search over recordings sampled at least N times, default 10) |
| `works <text> [--bm25]` | search the underlying songs (Works): version and artist counts per song (`--bm25` is the before path) |
| `versions <work-id>` | every recorded version of one Work |
| `connected <text>` | hybrid search expanded into upstream lineage in one Cypher statement |
| `song <id>` | show one recording |
| `roots <id>` | sample chains back to the oldest roots |
| `ancestors <id>` | every upstream source, shortest first |
| `descendants <id>` | everything that sampled it |
| `family <id>` | covers / versions of the same song |
| `clearance <id> [--list]` | upstream sources, credited artists, underlying songs and gaps; `--list` names the artists and songs |
| `dossier <id> [--json]` | the whole clearance card - sources, artists, songs, roots, downstream reach, unknowns, deepest chain - in one statement |
| `ghost <id> [--json]` | name the upstream sources with neither an artist credit nor a song (the dossier's unknowns), as a most-sampled-first research queue |
| `bridge <a> <b>` | shortest sample path between two recordings |
| `top` | most sampled recordings |
| `story` | the guided demo (also `python -m rootline.demo`) |
| `whatif --from <id> --to <id> --anchor <id>` | cut a sample credit in a transaction, measure, roll back |
| `stats` | store statistics |

## Verification and reproduction

```powershell
powershell -ExecutionPolicy Bypass -File .\verify.ps1   # Windows
python verify.py                                        # any OS: same 36 checks + rebuild
python tests/smoke.py
python tests/web_smoke.py
python tests/explorer_smoke.py
python tests/edge_cases.py
python tests/quickstart.py
python tests/api_smoke.py
python tests/mcp_smoke.py
python tests/mcp_domain.py
python tests/docs_consistency.py
python tests/fresh_clone.py
python bench/compare.py
python bench/filtered_search.py
python bench/dossier.py
python bench/ghost.py
python bench/explorer_search.py
python bench/explorer_ux.py
python bench/api_latency.py
python benchmarks/warm.py
python benchmarks/run_benchmarks.py
python -m rootline.demo
```

`verify.ps1` runs 36 measured checks (node/edge thresholds, the Winstons'
"Amen, Brother", sampling counts for "Amen, Brother" and "Think (About
It)", chain depth, covers, clearance on both the artist and song sides, artist search,
native full-text search (punctuation-free, one-edit fuzzy, artist index),
accent folding (`jurgens` -> Udo Jürgens), filtered vector search returning
the influential "Amen, Brother" first, the ghost explainer naming the dossier's 12 unknowns as a queue (Get Nekkid first), `PROFILE` plan evidence, the zero-install explorer snapshot, a bridge from a
recording to itself (0 hops, not a cycle), and the adversarial CLI edge cases -
negative `--limit`, an oversized `--limit`, missing store, a what-if with no such credit or anchor, a store path containing a space, a unicode path, a path over 260 characters, a read-only store, a truncated store, and bad build seeds - which must fail cleanly, never with a
traceback), then the README quickstart commands (demo, search, hybrid search,
connected lineage, the one-statement dossier, the localhost server) must each reach a first result, and the
web API must answer from one warm native HTTP Query API server at least 3x
faster per request than the one-shot CLI, and the domain MCP server must answer
its nine lineage tools over one open store, and the README and DISCLOSURE claims
must agree with the store, the CLI table and the shipped scripts, and a fresh
clone of the tracked files must run a hybrid search and regenerate the explorer
byte-identically, against the committed store, then **rebuilds the store from
`data/seed.json`** into `.verify\`, runs the same 36 checks again, and finally
compares the exact node/relationship inventory of both stores (so a stale or
hand-edited committed store fails, not just one below a threshold). Exit code
is non-zero on any failure.
Measured run on 2026-12-11: rebuild took 18.3 s wall (15.9 s engine time,
`benchmarks/run_benchmarks.py` 1x ingest), produced a store with the same node
and relationship counts as the committed one, and printed `VERIFY PASSED`.
`tests/smoke.py` additionally exercises every query in `rootline/queries.py`
including the transactional what-if. `tests/explorer_smoke.py` proves the
static explorer is server-free, holds the full graph (8,543 recordings /
1,252 SAMPLES / 4,901 PERFORMED_WORK - the exporter refuses the harness
100-row output cap), renders real titles with the root path highlighted,
rescues a typo in ranked search, draws all 40 demo nodes with the show-all
control, animates the 4-node chain, round-trips `#song/#a/#b/#q` deep links,
and reproduces the live clearance
(39 / 8 / 27 / 12) and bridge (2 hops) answers in-browser; regenerate it with
`python -m rootline.export_explorer`, measure its search with
`python bench/explorer_search.py` and its UX with `python bench/explorer_ux.py`.
`tests/docs_consistency.py` recomputes every store number quoted in this README
(byte size, node/relationship counts, index list, label table, clearance card,
Hallelujah family, influential pool, top-sampled rows) and checks the CLI table,
the MCP tool list, every referenced script and the DISCLOSURE against the code;
`tests/fresh_clone.py` copies the tracked files (or the tree without caches)
into a path containing a space, runs one hybrid search and regenerates the
explorer byte-identically.

Re-fetching the data (needs network, optional - the seed is committed):

```powershell
python data/seed_musicbrainz.py
```

`verify.ps1` runs in Windows PowerShell; `python verify.py` performs exactly the
same 36 checks plus the same rebuild on any OS (macOS, Linux, Windows), so CI or
a judge without PowerShell can reproduce end to end. The app, CLI and store are
cross-platform.

## Data, licenses, disclosure

- Code: MIT (see LICENSE).
- Data: MusicBrainz metadata. Core data is CC0, supplementary data is
  CC BY-NC-SA 3.0 - see https://musicbrainz.org/doc/About/Data_License. The
  committed subset stays under those terms.
- No code from the owner's earlier projects is reused: see DISCLOSURE.md.

## Project docs

- [BENCHMARKS.md](BENCHMARKS.md) - measured benchmark suite (graph vs flat, 1x/5x/10x scale, cold start, memory, warm-vs-cold + concurrency, app quality battery)
- [DEMO_SCRIPT.md](DEMO_SCRIPT.md) - the 1-2 minute video shot list
- [SUBMISSION_TEXT.md](SUBMISSION_TEXT.md) - Devpost fields
- [PUBLISH_STEPS.md](PUBLISH_STEPS.md) - how to push and submit
- [DISCLOSURE.md](DISCLOSURE.md) - reused code and data disclosure
- [docs/agents.md](docs/agents.md) - the store as MCP context for AI agents
- [docs/relate_notes.md](docs/relate_notes.md) - what we verified about Relate itself
- [web/explorer.html](web/explorer.html) - zero-install offline explorer snapshot (double-click; regenerate with `python -m rootline.export_explorer`)

