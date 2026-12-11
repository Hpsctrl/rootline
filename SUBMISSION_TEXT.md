# Submission text (Devpost fields)

**Project name:** Rootline
**Tagline:** The family tree of every song.

## Inspiration
I edit video for a living, so I spend half my life deciding whether a track is
safe to use. Every song is built on older songs - a drum break, a cover, a
remix - and that history is scattered across the internet when you need it in
one place. I wanted to open one file, type a song, and see its whole family
tree.

## What it does
Rootline is a local music-lineage explorer. Search any song in the store and
you get:
- **Ranked, typo-tolerant search** - three native Relate BM25 full-text indexes
  mean "funky drummer part 1" finds the recording despite the comma, and
  "funky drumer" finds it too. Exact title and artist hits rank above one-edit
  fuzzy matches, all inside the engine. The indexes fold accents to ASCII
  (`standard-folding`), so "beyonce" finds Beyoncé; a second, filtered vector
  index (`WITH` + `WHERE` inside `SEARCH`) resolves a half-remembered name to
  the influential original everyone sampled - only 13 of 8,543 recordings
  are sampled 10+ times (hit@1 4/10 -> 10/10 on measured lookups).
- **Song search** - a title resolves to the underlying Work, so "hallelujah"
  returns one song with its whole family of recorded versions (100 in this
  store) instead of a list of unrelated performances.
- **Lineage** - the sample ancestry and the legacy of a recording drawn as one
  tree: which older records it borrowed from, and which newer records borrowed
  from it.
- **Roots** - the end of each recorded sample chain, including a three-hop
  path from "A to G" back to the Winstons' "Amen, Brother".
- **Versions** - recordings of the same underlying song in this dataset,
  because they point at one Work node.
- **Bridge** - the shortest sample path between two recordings, if one exists
  in this store within 12 hops.
- **Clearance research, both sides** - a sample involves a recording and the
  song it performs. "Blow My Speakers Up" has 39 reachable sources; 9 have
  artist credits in this store, leaving 30 without one. One more hop from each
  source to its underlying song (Work) links 27 sources to 27 songs, so only 12
  sources have neither. Credits and songs are leads to investigate, not a
  determination of ownership.
- **Agent context (MCP)** - the same file is read-only context for AI agents.
  Relate's built-in MCP server (`relate serve --load ... --mcp stdio`) exposes
  `read_cypher` and `get_schema`; a keyless client and test
  (`python -m rootline.agent`, `tests/mcp_smoke.py`) get the same 39 / 8 / 9
  clearance answers over MCP and confirm that writes are refused. In a test
  run, an OpenCode agent wrote its own 8-hop Cypher and answered 39 sources and
  8 artists. `rootline/mcp_server.py` adds a stdlib domain MCP server with nine
  purpose-built tools (search, song, clearance, bridge, lineage, roots, works,
  versions, stats) over one warm store, checked by `tests/mcp_domain.py`.

It ships with a persistent Relate store (a single `.rl` file) built from real
MusicBrainz metadata, so it works offline with no API keys or database server.
It also ships `web/explorer.html`: a zero-install, double-click offline
snapshot (embedded graph, no fetch, no CDN) generated from the store by
`python -m rootline.export_explorer`. It boots on the clearance story, has a
three-beat demo bar (clearance, an animated 3-hop chain from Amen, Brother to a
modern hit, and a 2-hop bridge), searches with ranking and typo tolerance in
the browser (literal token scan 9/13 vs ranked 13/13 hit@3 on the same 13
lookups, median 22.4 ms), draws every node of the demo clearance on request
(33 -> 40), keeps its whole view in the URL hash (`#song=...&a=...&b=...&q=...`)
so any view is shareable, and recomputes lineage, clearance and bridge answers
with the root path highlighted; `tests/explorer_smoke.py` proves those answers
match the live server (39 sources / 8 artists / 27 songs / 12 neither, bridge
in 2 hops) and `bench/explorer_ux.py` measures the beats and deep links.

## How it was built
- **Relate by Neo4j** is the only database. The graph is one file:
  `store/rootline.rl`.
- A one-time Python seeding script fetches MusicBrainz metadata (recordings,
  artists, works, and their sample/cover/remix relationships) with the public
  web service, respecting its rate limit and caching every response.
- A loader turns the committed seed into the Relate store with batched Cypher
  (`UNWIND ... CREATE`), then creates indexes.
- The graph work is Relate's openCypher engine end to end: variable-length
  `[:SAMPLES*1..8]` traversals for ancestry and roots, `ALL SHORTEST` for the
  bridge between two songs, `OPTIONAL MATCH` plus aggregates for clearance,
  `[:SAMPLES*1..8]->(:Recording)-[:PERFORMED_WORK]->(:Work)` to reach the
  songs behind every sampled recording,
  `CREATE INDEX` for id lookups, `CREATE FULLTEXT INDEX` with `SEARCH ... SCORE`
  for ranked search, and a read/write transaction with
  `.begin` / `.rollback` for the what-if.
- The CLI and the browser UI run Cypher against the store through the
  `relate` CLI or, for the web app, one warm native HTTP Query API server
  (`relate serve --http`, Neo4j Query API v2 shape). Python standard library
  only.
- Agents connect to that same store through `relate serve --database :memory:
  --load store/rootline.rl --mcp stdio` (`read_cypher`, `get_schema`); a tiny
  standard-library MCP client checks the answers in an automated test.

## Schema
Recordings sample other recordings; covers of the same song meet at a shared
Work node; artists are attached to the recordings they performed.

## Product capabilities, third-party tools and AI use
- **Relate capabilities used:** embedded single-file storage (`store/rootline.rl`),
  openCypher (variable-length `[:SAMPLES*1..8]`, `ALL SHORTEST`,
  `OPTIONAL MATCH` with aggregates, `CREATE INDEX`, `CREATE FULLTEXT INDEX`
  with `SEARCH ... SCORE AS` for ranked typo-tolerant search, accent-folding
  analyzer option on those indexes, native vector indexes on recordings,
  artists and Works with engine-side cosine re-ranking for hybrid search, and
  a filtered vector index (WHERE inside SEARCH over graph-derived
  `sampled_count`/`has_work`/`credited` properties), subquery expressions
  (`COUNT { }`, `COLLECT { }`) and a scoped `CALL (r) { }` for the one-statement
  provenance dossier), read/write
  transactions through the CLI's `.begin` / `.rollback`, the native HTTP Query
  API for the web app, and Relate's built-in
  MCP server (`read_cypher`, `get_schema`) as read-only agent context. The
  static explorer is a snapshot exported from the same store (no Relate
  runtime needed to open it).
- **Third-party tools and data:** Relate CLI v1.5.0, the Python 3 standard
  library, and MusicBrainz metadata (CC0 / CC BY-NC-SA - see the README).
  Nothing else is required and no API key is used at runtime.
- **AI tools:** the project was built by the owner working with an AI coding
  agent (OpenCode, running large language models) that drafted code, tests and
  documentation under the owner's direction. Every number and claim in this
  submission was checked by running the commands on this machine. No AI model
  runs inside the product, so the app works offline with no keys.

## Challenges
- MusicBrainz rate-limits aggressively; the crawler retries with backoff and
  caches every response, so the seed can be resumed without re-fetching.
- For shortest path, the SQLite baseline has to build both edge directions,
  recursively track hop counts and then find the minimum. Cypher names that
  traversal directly with `ALL SHORTEST`. The benchmark checks both answers
  against a Python traversal.
- Serving MCP with `--read-only` on the store file kept a lock that made the
  what-if transaction fail with `storage locked`. Loading the file into a
  read-only in-memory server fixed it; the MCP test now checks that the file
  stays writable while an agent is connected.
- Sample relationships are community-maintained, so the graph is honest about
  what is recorded, not a legal clearance authority.

## What's next
- More relationship types (interpolations, direct covers, remix-of-remix).
- Release and label nodes for richer clearance trees.
- A live in-browser Relate (WASM) build replacing the static snapshot, so the
  tab runs the same Cypher instead of recomputed snapshot answers.

## Built with
relate, neo4j, cypher, mcp, python, musicbrainz, html, javascript
