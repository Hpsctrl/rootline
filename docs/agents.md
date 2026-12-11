# Rootline as connected context for AI agents (MCP)

Rootline's store is not only for the bundled UI. Relate ships its own MCP
server, so any MCP host (an AI coding assistant, a desktop chat app, your own
agent) can ask the music-lineage graph multi-hop questions directly, against
the same committed `store/rootline.rl`, read-only. Nothing here needs an API
key: Relate's MCP server is the `relate` binary itself (and Rootline also ships
its own domain MCP server, described below).

## Start the MCP server

From the repo root:

```sh
relate serve --database :memory: --load store/rootline.rl --mcp stdio
```

`--database :memory: --load <store>` copies the committed store into a
read-only in-memory graph and releases the file; writes fail. We tried
`--database store/rootline.rl --read-only` first. It also serves correctly,
but while it runs, every writer open of the file (the what-if transaction,
`verify.ps1`) fails with exit 5, `storage locked`. With the in-memory load,
`verify.ps1` passed while OpenCode held a live MCP connection. The agent sees
the store as it was when the server started.

`--mcp stdio` speaks newline-delimited JSON-RPC on stdin/stdout, which is what
local MCP hosts launch. Relate exposes two tools on this surface:

| Tool | What it does |
|---|---|
| `read_cypher` | run one read-only Cypher statement with `parameters`; returns rows, column types and timings |
| `get_schema` | labels, property types, counts and relationship types, inferred from the store |

## Rootline's own domain MCP server

`rootline/mcp_server.py` (stdlib only) speaks the same MCP stdio transport but
exposes the app's questions as nine tools, so an agent does not have to write
Cypher:

| Tool | Arguments | Answers |
|---|---|---|
| `search` | `query`, `limit` | ranked hybrid (BM25 + vector) recording/artist hits |
| `song` | `recording_id` | one recording: title, artist, year, length |
| `clearance` | `recording_id`, `limit` | upstream sources, credited artists, underlying songs, gaps |
| `bridge` | `a`, `b` | shortest sample path and hops between two recordings |
| `lineage` | `recording_id`, `direction`, `limit` | upstream sources or downstream borrowers |
| `roots` | `recording_id`, `limit` | sample chains back to root recordings |
| `works` | `query`, `limit` | underlying songs with version/artist counts |
| `versions` | `work_id`, `limit` | every recorded version of one Work |
| `stats` | - | nodes per label, relationships per type |

It opens one native `relate serve --http` process for the session and sends
every tool call to it, so calls are milliseconds instead of one CLI process
each; it cannot write. Launch it with
`python -m rootline.mcp_server --db store/rootline.rl`, and give a host the same
`mcpServers` shape with `"command": "<python>"` and
`"args": ["-m", "rootline.mcp_server", "--db", "<repo>/store/rootline.rl"]`.
`tests/mcp_domain.py` drives every tool and asserts the answers.

## See exactly what an agent sees (keyless)

```sh
python -m rootline.agent
python tests/mcp_smoke.py
```

`rootline/agent.py` is a small (under 200 lines) MCP client (standard library only). It starts
the server above, performs the MCP handshake, calls `get_schema`, then sends the
same Cypher the app uses (`rootline/queries.py`) through `read_cypher`.
Output measured on 2026-12-11:

```
ROOTLINE over MCP - what an AI agent sees
server: relate serve --database :memory: --load store/rootline.rl --mcp stdio
connected: relate-mcp 1.5.0
tools: read_cypher, get_schema
schema labels: Artist (1194), Recording (8543), Work (458)

Q: What does 'Blow My Speakers Up' stand on, and who is credited?
A: 39 upstream recordings (up to 8 SAMPLES hops); 9 have an artist credit, 30 do not.
   James Brown (2): Funky Drummer, The Payback
   Daft Punk (1): Voyager
   Kendrick Lamar (1): King Kunta
   Kesha (1): Tik Tok
   LMFAO (1): Party Rock Anthem
   Mark Ronson (1): Uptown Funk
   Taylor Swift (1): Shake It Off
   The Winstons (1): Amen, Brother
   composition side: 27 of those sources link to a Work (27 distinct songs); 12 have neither a credit nor a song.
   most recorded upstream song: Shake It Off (86 versions)

Q: How is 'Think (About It)' connected to 'Amen, Brother'?
A: 2 hop(s): Think (About It)  ~  IS MASHCORE A GOOD WAY TO GET LAID???  ~  Amen, Brother

Q: (agent tries to write) CREATE (:Recording {id: 'agent-was-here'})
A: refused: Only MATCH queries are allowed for read-query; matching nodes afterwards: 0
Credits are research leads, not rights-holder information or permission.
```

`tests/mcp_smoke.py` asserts those answers (39 / 8 / 9, James Brown's two
sources, 27 songs with 12 gaps, the 2-hop bridge, the refused write), checks
that a writer can still open the store file while the MCP server is connected,
and exits non-zero on failure.

## Connect an MCP host

Print a ready-made config with absolute paths for your machine:

```sh
python -m rootline.agent --config
```

It prints the common `mcpServers` shape:

```json
{
  "mcpServers": {
    "rootline": {
      "command": "<path to relate>",
      "args": ["serve", "--database", ":memory:", "--load", "<repo>/store/rootline.rl", "--mcp", "stdio"]
    }
  }
}
```

For OpenCode, the equivalent `opencode.json` entry is:

```json
{
  "$schema": "https://opencode.ai/config.json",
  "mcp": {
    "rootline": {
      "type": "local",
      "command": ["relate", "serve", "--database", ":memory:", "--load", "<repo>/store/rootline.rl", "--mcp", "stdio"],
      "enabled": true
    }
  }
}
```

Tested host: OpenCode. With that config, `opencode mcp list` reported
`rootline  connected` (the first call showed `pending` while the store
loaded), and `verify.ps1` passed while that connection stayed open. Other hosts were not tested; the `mcpServers` shape is
printed for convenience. Use absolute paths, because a host may start the
server from a different working directory.

## Observed agent run (optional, uses the host's own LLM)

This is the only step in the repo that involves an LLM, and it is not needed
for anything else. On 2026-12-11 we asked an OpenCode agent, restricted to the
Rootline MCP tools:

> How many distinct upstream recordings does
> bccaafb3-83a7-406e-aaf7-a03408122e3c have within 8 SAMPLES hops, and which
> credited artists (via BY) are upstream?

The agent called `get_schema`, then `read_cypher` with this query it wrote
itself (this run used the earlier `--read-only` server command; the store and
tools are the same):

```cypher
MATCH (r:Recording {id:$id})-[:SAMPLES*1..8]->(u:Recording)
WITH DISTINCT u
OPTIONAL MATCH (u)-[:BY]->(a)
RETURN count(DISTINCT u) AS upstream,
       collect(DISTINCT a.name) AS artists
```

It answered **39 distinct upstream recordings** credited to **8 artists**
(Daft Punk, James Brown, LMFAO, The Winstons, Taylor Swift, Mark Ronson,
Kendrick Lamar and Kesha): the same numbers as the app, the CLI and
`tests/mcp_smoke.py`. LLM output varies between runs; the deterministic check
is `tests/mcp_smoke.py`.

## Cypher notes for agents (Relate v1.5.0, verified)

Give these to an agent alongside the tools; they are the traps we hit:

- Bound variable-length hops (`[:SAMPLES*1..8]`). Per `relate serve --help`,
  bounds above `--max-traversal-depth` (default 500) are rejected.
- Put two variable-length segments in **separate** `MATCH` clauses. In one
  clause, `(a)-[:SAMPLES*1..8]->(x)<-[:SAMPLES*1..8]-(b)` returned no rows.
- For shortest paths use `MATCH p = ALL SHORTEST (a)-[:SAMPLES*..12]-(b)`;
  `shortestPath(...)` raised `ShortestPathCommonEndNodes` on distinct nodes.
- A `WHERE` directly after `OPTIONAL MATCH` was ignored; add `WITH ...` first.
- Aggregating over an empty `MATCH` returns zero rows rather than a 0 count;
  anchor with `MATCH (r {id: $id})` and use `OPTIONAL MATCH` for the traversal.
- For fuzzy title/artist lookup use the committed full-text indexes:
  `MATCH (r:Recording) SEARCH r IN (FULLTEXT INDEX recording_title FOR $q LIMIT $k)
  SCORE AS score`. The inner `LIMIT` is required, and `score` must be carried
  through later `WITH` clauses to `ORDER BY`.
- Artist credits are research leads, not rights-holder information.
