# Relate notes: what we verified on this build

Rootline is built on [Relate by Neo4j](https://relatedb.ai) v1.5.0 (the `relate`
CLI). Nothing here is guessed: every item was checked by running commands
against real stores while building this project.

## Store and persistence
- A database can be a directory, a single `.rl` file, or `:memory:`.
  Rootline commits one file: `store/rootline.rl`.
- Data written in one process is visible after reopening the file in a new
  process (verified).
- One writer process per database is the safe model.

## CLI
- `relate query "<cypher>" --database <path>` runs one statement.
  `--mode table|jsonl|envelope|toon` changes the output; envelope mode also
  reports `timings.elapsed_ms`, which the benchmark uses.
- `relate query --database <path>` with a script on stdin runs several
  statements separated by `;`, including the REPL dot-commands
  `.begin` / `.rollback` (Rootline's what-if uses this).
- Parameters are `$name`; the CLI JSON-parses `--param` values, so text is
  passed as a JSON string.

## Cypher features Rootline relies on
- Variable-length relationships: `(a)-[:SAMPLES*1..8]->(b)` for ancestry.
- Quantified path selector for the bridge: `MATCH p = ALL SHORTEST
  (a)-[:SAMPLES*0..12]-(b)`. The zero lower bound matters: with `*..12`, a
  recording bridged to itself has no zero-length path, so `ALL SHORTEST`
  returns the shortest cycle instead (measured: 4 hops for Amen, Brother).
  With `*0..12` the same request returns the honest 0-hop path.
- Named paths plus list comprehensions over `nodes(p)` for the CLI and the
  web tree.
- `CREATE INDEX ... FOR (n:Label) ON (n.id)` and `SHOW INDEXES`.
- `CREATE FULLTEXT INDEX ... ON EACH [n.prop]` plus `MATCH (n:Label) SEARCH n
  IN (FULLTEXT INDEX <name> FOR $q LIMIT $k) SCORE AS score`. The `LIMIT`
  inside the `SEARCH` clause is mandatory in 1.5.0. `SCORE AS` must be carried
  through later `WITH` clauses before `ORDER BY score`. Lucene syntax works:
  `amen brother` matches "Amen, Brother", `amne~1` allows one edit. Four
  branches can be fused with `CALL () { ... UNION ALL ... }` in one statement.
  Full-text indexes are also visible in `SHOW INDEXES` with type `FULLTEXT`.
- `CREATE VECTOR INDEX <name> FOR (n:Label) ON (n.prop) OPTIONS
  {indexConfig: {\`vector.dimensions\`: 64}}` works in 1.5.0, and 1.5.0 accepts
  a typed vector property written as `vector([...], 64, FLOAT32)` in `SET`.
  `MATCH (n:Label) SEARCH n IN (VECTOR INDEX <name> FOR $v LIMIT $k) SCORE AS
  score` works with a plain Python list of 64 floats as `$v`. The inner
  `LIMIT` is mandatory, as with full-text `SEARCH`.
- `vector.similarity.cosine(vec, $v)` is a native Cypher function: it scores
  candidates inside `MATCH ... RETURN` with no Python-side ranking. It rejects
  an all-zero vector, so `rootline/fingerprint.py` gives empty titles a valid
  unit direction.
- Six `SEARCH` branches (four BM25, two vector) can be combined with
  `CALL () { ... UNION ALL ... }`, followed by `WITH DISTINCT id` to dedupe
  candidates. `PROFILE` of that statement carries `VectorScanMatrix: 2` in
  the plan (the two native vector index scans), which `verify.ps1` asserts.
- `CREATE FULLTEXT INDEX ... OPTIONS {indexConfig: {\`fulltext.analyzer`:
  'standard-folding'}}` works in 1.5.0: `jurgens` finds "Udo Jürgens" and
  `beyonce` finds "Beyoncé", where the default analyzer returns nothing
  (measured on a scratch copy, then shipped). A second full-text index on the
  same label+properties with a different analyzer is rejected with
  `EquivalentSchemaRuleAlreadyExists`, so folding replaces the index at build
  time rather than sitting beside it. ASCII queries are unaffected.
- Filtered vector search works in 1.5.0: `CREATE VECTOR INDEX ... WITH
  [r.sampled_count, r.has_work, r.credited]` creates a second index beside
  `recording_vec`, and `SEARCH r IN (VECTOR INDEX recording_vec_infl FOR $v
  WHERE r.sampled_count >= 10 LIMIT $k)` filters before ranking/LIMIT
  (`SHOW INDEXES` lists the WITH properties after `vec`). On this store the
  >=10 pool is 13 of 8,543 recordings; filtered hit@1 on influential targets
  measured 10/10 vs 4/10 unfiltered (`bench/filtered_search.py`).
- Weighted reciprocal rank fusion (`sum(weight/(60+rank+1))`) also runs in
  1.5.0, but on this store it diluted ranking: the native cosine re-rank was
  strictly better on two-edit typos, so that is what Rootline ships.
- Read/write transactions with rollback through the dot-commands.
- In the clearance report, `count(DISTINCT CASE WHEN a IS NOT NULL THEN
  src END)` counts upstream recordings that have an artist node. Grouping on
  the selected recording with `WITH r, ...` keeps a zero-count row for a real
  recording with no samples, without making up a row for an unknown ID.
- `WITH DISTINCT a, src` followed by `collect({id: src.id, title: src.title})`
  returns clickable sources grouped by artist, without counting repeat paths.
- Subquery expressions and scoped subqueries run in 1.5.0: `COUNT { MATCH ...
  RETURN DISTINCT x }`, `COLLECT { ... RETURN DISTINCT x ORDER BY x LIMIT 5 }`
  (the body must end in exactly one return column) and
  `CALL (r) { MATCH p=... RETURN max(length(p)) AS deepest }`. They read the
  outer `r` without a scope clause for COUNT/COLLECT, and `CALL (r)` names it.
  Rootline's one-statement provenance dossier (`queries.DOSSIER`) uses all
  three and returns the same numbers as the seven separate aggregate
  statements (measured by `bench/dossier.py`).

## Quirks found by running it (v1.5.0)
- A `WHERE` after `OPTIONAL MATCH` is ignored. Rootline inserts a `WITH`
  barrier before the `WHERE` (see `rootline/queries.py`).
- An aggregate over an empty match returns zero rows, not one row with a
  zero count. Rootline uses `OPTIONAL MATCH` where a zero must still print.
- Two variable-length segments in one `MATCH` clause silently return nothing;
  splitting them into two `MATCH` clauses returns the right rows.
- `shortestPath((a)-[*..n]-(b))` errors with `ShortestPathCommonEndNodes` even
  for different endpoints; the quantified-path `ALL SHORTEST` form works.
- In script mode, variables do not carry across statements: a later statement
  must re-`MATCH` nodes by property instead of reusing a binding.
- String escaping uses `\'`; Neo4j-style doubled quotes `''` are a parse error.
- A negative limit is rejected by the engine: `SEARCH ... LIMIT` fails with
  `NumberOutOfRange`, a plain `LIMIT` with `NegativeIntegerArgument`. The CLI
  validates `--limit` (0 or greater) before sending it.
- A missing store opened through the Python wrapper is one clean error; the
  `relate` CLI itself reports `storage error: database not found` and exits 1.
  Rootline's CLI prints one `error:` line and exits 1 instead of a traceback.

## MCP surface (v1.5.0, verified 2026-12-11)
- `relate serve --database store/rootline.rl --read-only --mcp stdio` serves
  newline-delimited MCP JSON-RPC on stdin/stdout (no auth on stdio) and exits
  cleanly when stdin closes. `initialize` reports `relate-mcp` `1.5.0`.
- While that read-only server runs, other `--read-only` opens of the `.rl`
  work, but a writer open fails with exit 5 (`storage locked`).
- `relate serve --database :memory: --load store/rootline.rl --mcp stdio`
  loads a read-only in-memory copy and releases the file; a writer open of the
  file then succeeds. `serve` requires `--database` even though `--load`
  help describes `:memory:` as the default target (without it: "serve
  requires --database").
- Tools: `read_cypher` (`statement`, `parameters`, `timeout_seconds`) and
  `get_schema` (`sample_size`, -1 for all). Results are one JSON text block
  with `columns`, `columnTypes`, `rows`, stats and timings.
- A `CREATE` through `read_cypher` returns `isError: true` with "Only MATCH
  queries are allowed for read-query"; the store is unchanged.
- `get_schema` infers types from a sample: with `sample_size` 200 it omitted
  `DJ_MIX_OF`; with -1 it listed all seven relationship types on Recording.
  `rootline/agent.py` asks for -1.

## HTTP Query API surface (v1.5.0, verified 2026-12-11)
- `relate serve --database <store> --http <port> --auth none --read-only`
  serves `POST /db/neo4j/query/v2` (Neo4j Query API v2 shape:
  `data.fields` + `data.values`, plus `timings`) and a public `GET /`
  discovery document. Plain JSON parameters are accepted as-is.
- `--auth none` is what keeps it credential-free on loopback; with the default
  auth, `serve` persists a `<store>.auth-token` file beside the store.
- A statement over HTTP takes ~1-3 ms wall on the committed store (engine
  `execute_ms` ~0.3-1 ms for point and traversal lookups); one `relate query`
  CLI process costs ~270 ms because it starts a process and opens the store.
  That is the whole reason `server.py` now keeps one `serve` open.
- A `PROFILE` answer carries the plan as `profiledQueryPlan` (the CLI envelope
  calls it `plan`); `EXPLAIN` uses `queryPlan`.
- While a read-only `serve` is open, a writer from another process fails with
  exit 5 `storage locked` (measured on a scratch copy) even though the docs
  describe a read-only open as taking no writer lease. The app therefore puts
  its child in a Windows Job Object with kill-on-close, so a hard-killed app
  never orphans the server and blocks `rootline.build`.

These notes are the record of that verification. `RELATE_FACTS`-style claims
in the README all come from runs on the committed store.
