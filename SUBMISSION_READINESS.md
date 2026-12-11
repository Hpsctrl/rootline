# Submission readiness

Rootline is a locally runnable hackathon entry. It is **not yet published or
submitted**. Deadline: **2026-12-12 07:30 IST**.

## Ready locally

- One persistent Relate store, `store/rootline.rl`, tracked with the exact
  seed, schema and offline rebuild instructions. The app uses Relate for
  path finding, artist credits, cover relationships, ranked BM25 full-text
  search (three native full-text indexes, exact + one-edit fuzzy), song-level
  search over Works, and the what-if transaction.
- Browser UI, CLI and a deterministic terminal demo. The clearance example
  shows both sides of a sample: credited source recordings (master side) and
  the underlying songs one hop further (composition side), plus the gaps in
  the store's metadata (30 sources without an artist credit, 12 with neither).
- Keyless, read-only access via Relate's built-in MCP server and Rootline's own
  nine-tool domain MCP server, each with a smoke test.
- PowerShell and Python verification, plus query and HTTP API smoke tests.
  Demo instructions and exact commands are in [DEMO_SCRIPT.md](DEMO_SCRIPT.md).
- [publish.ps1](publish.ps1) builds and verifies a fresh single-commit checkout.
  It requires the snapshot to match `last_good` and use a neutral project
  author and committer. It never pushes the private development history or its
  tags.
- [SUBMISSION_TEXT.md](SUBMISSION_TEXT.md), MIT license and disclosure.

## Owner actions before the deadline

1. Follow [PUBLISH_STEPS.md](PUBLISH_STEPS.md) to prepare a fresh checkout
   and push the verified public snapshot only, not the private development
   history. Confirm the
   GitHub repository is public, has the `relate` topic and contains
   `store/rootline.rl`.
2. Rehearse the browser shots and record the 90-second demo. The stored data
   and HTTP routes are verified; artist credits are not rights clearance. A
   headless Chrome run on 2026-12-11 rendered both demo pages without a JS
   error (lineage: 7 nodes / 6 edges; clearance: 39 / 8 / 30). A second run
   on 2026-12-11 ~03:12 IST rendered the song cards (27 songs, 30 -> 12).
3. Attach the video and public GitHub URL, paste the prepared text, and submit
   on Devpost. No submission has been made from this workspace.

A short owner runbook with a 45-60 minute budget is at
`D:\Newton_Engine\START_HERE.md` (outside the repo on purpose).
