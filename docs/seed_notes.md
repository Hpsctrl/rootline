# Seed data notes

`data/seed.json` is a one-time snapshot of MusicBrainz metadata, fetched by
`data/seed_musicbrainz.py` through the public MusicBrainz Web Service.

- Seeds: a hand-picked list of sample-heavy and heavily-covered recordings
  across hip-hop, electronic, pop, rock and Indian film music (see `SEEDS` in
  the script).
- Crawl: breadth-first over sample/remix/mashup/edit relationships (depth 4),
  then every recording of each Work touched, so covers of the same song meet at
  one `Work` node.
- Every API response is cached under `data/cache/` (gitignored); re-running the
  script resumes instead of re-fetching.
- The committed seed is the exact input `rootline/build.py` loads, so the store
  is reproducible without network access.

MusicBrainz sample relationships are community-maintained: the graph records
what has been documented, and missing edges are missing documentation, not
proof that no sample exists. This is a lineage explorer, not a legal clearance
authority.
