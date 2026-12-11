"""Cypher queries that express Rootline's graph logic.

Every query is multi-hop by nature: lineage is a recursive traversal, not a
column lookup. Queries live here so the CLI, the web app and verify.ps1 all
exercise the same statements.
"""

# NOTE: Relate 1.5.0 ignores WHERE clauses that follow OPTIONAL MATCH
# (verified 2026-12-11 on a scratch store). The WITH barrier + coalesce
# below is required for correct filtering - see RELATE_FACTS.md.
SEARCH = """
MATCH (r:Recording)
OPTIONAL MATCH (r)-[:BY]->(a:Artist)
WITH r, a
WHERE toLower(r.title) CONTAINS toLower($q) OR coalesce(toLower(a.name), ' ') CONTAINS toLower($q)
RETURN r.id AS id, r.title AS title, a.name AS artist, r.first_release AS year
ORDER BY year, title
LIMIT $limit
"""

# Ranked search over the store's two BM25 full-text indexes. Four branches
# run in one statement: literal title, literal artist, one-edit-fuzzy title and
# one-edit-fuzzy artist. Literal matches sort before fuzzy ones, then by BM25
# score. `$fq` carries the fuzzy spelling of `$q`; `$limit` bounds each index
# search as SEARCH requires (the caller's LIMIT trims the merged list). BM25
# matches any query term (OR), not a quoted phrase.
SEARCH_FULLTEXT = """
CALL () {
  MATCH (r:Recording)
  SEARCH r IN (FULLTEXT INDEX recording_title FOR $q LIMIT $limit) SCORE AS score
  OPTIONAL MATCH (r)-[:BY]->(a:Artist)
  RETURN r.id AS id, r.title AS title, a.name AS artist, r.first_release AS year,
         score, 0 AS tier
  UNION ALL
  MATCH (a:Artist)
  SEARCH a IN (FULLTEXT INDEX artist_name FOR $q LIMIT $limit) SCORE AS score
  MATCH (a)<-[:BY]-(r:Recording)
  OPTIONAL MATCH (r)-[:BY]->(artist:Artist)
  RETURN r.id AS id, r.title AS title, artist.name AS artist, r.first_release AS year,
         score, 0 AS tier
  UNION ALL
  MATCH (r:Recording)
  SEARCH r IN (FULLTEXT INDEX recording_title FOR $fq LIMIT $limit) SCORE AS score
  OPTIONAL MATCH (r)-[:BY]->(a:Artist)
  RETURN r.id AS id, r.title AS title, a.name AS artist, r.first_release AS year,
         score, 1 AS tier
  UNION ALL
  MATCH (a:Artist)
  SEARCH a IN (FULLTEXT INDEX artist_name FOR $fq LIMIT $limit) SCORE AS score
  MATCH (a)<-[:BY]-(r:Recording)
  OPTIONAL MATCH (r)-[:BY]->(artist:Artist)
  RETURN r.id AS id, r.title AS title, artist.name AS artist, r.first_release AS year,
         score, 1 AS tier
}
WITH id, title, artist, year, min(tier) AS tier, max(score) AS score
RETURN id, title, artist, year, tier, score
ORDER BY tier, score DESC, year, title
LIMIT $limit
"""

# Native Relate hybrid search. One statement, no Python-side scoring and no
# external embeddings or API keys. Six index searches (literal + one-edit-fuzzy
# BM25 over title and artist, and the two native vector indexes) contribute
# candidate ids; the engine then re-ranks every candidate with its own
# `vector.similarity.cosine` against the query fingerprint. `$v` is a
# deterministic offline fingerprint (rootline/fingerprint.py); `$k` bounds each
# index search. The whole retrieval and ranking happens inside Relate.
_HYBRID_PREFIX = """
CALL () {
  MATCH (r:Recording)
  SEARCH r IN (FULLTEXT INDEX recording_title FOR $q LIMIT $k) SCORE AS score
  RETURN r.id AS id
  UNION ALL
  MATCH (r:Recording)
  SEARCH r IN (FULLTEXT INDEX recording_title FOR $fq LIMIT $k) SCORE AS score
  RETURN r.id AS id
  UNION ALL
  MATCH (a:Artist)
  SEARCH a IN (FULLTEXT INDEX artist_name FOR $q LIMIT $k) SCORE AS score
  MATCH (a)<-[:BY]-(r:Recording)
  RETURN r.id AS id
  UNION ALL
  MATCH (a:Artist)
  SEARCH a IN (FULLTEXT INDEX artist_name FOR $fq LIMIT $k) SCORE AS score
  MATCH (a)<-[:BY]-(r:Recording)
  RETURN r.id AS id
  UNION ALL
  MATCH (r:Recording)
  SEARCH r IN (VECTOR INDEX recording_vec FOR $v LIMIT $k) SCORE AS score
  RETURN r.id AS id
  UNION ALL
  MATCH (a:Artist)
  SEARCH a IN (VECTOR INDEX artist_vec FOR $v LIMIT $k) SCORE AS score
  MATCH (a)<-[:BY]-(r:Recording)
  RETURN r.id AS id
}
WITH DISTINCT id
MATCH (r:Recording {id: id})
OPTIONAL MATCH (r)-[:BY]->(a:Artist)
WITH r, a, vector.similarity.cosine(r.vec, $v) AS sim,
     CASE WHEN a IS NULL THEN 0.0 ELSE vector.similarity.cosine(a.vec, $v) END AS asim
WITH r.id AS id, r.title AS title, a.name AS artist, r.first_release AS year,
     CASE WHEN asim > sim THEN asim ELSE sim END AS score
"""

HYBRID_SEARCH = _HYBRID_PREFIX + """
RETURN id, title, artist, year, score
ORDER BY score DESC, title, id
LIMIT $limit
"""

# Connected hybrid search: the same native ranking, but the winning
# recordings are expanded into their upstream lineage in the *same* statement
# (up to four SAMPLES hops). This is the connected-context half: find a track
# from a half-remembered name and immediately see what it stands on.
HYBRID_CONNECTED = _HYBRID_PREFIX + """
ORDER BY score DESC, title, id
WITH collect({id: id, title: title, artist: artist, year: year, score: score}) AS hits
UNWIND hits[0..$limit] AS hit
OPTIONAL MATCH (hit_rec:Recording {id: hit.id})-[:SAMPLES*1..4]->(src:Recording)
WITH hit, collect(DISTINCT src.title) AS sources
RETURN hit.id AS id, hit.title AS title, hit.artist AS artist, hit.year AS year,
       hit.score AS score, size([s IN sources WHERE s IS NOT NULL]) AS sources,
       [s IN sources WHERE s IS NOT NULL][0..5] AS upstream
ORDER BY score DESC, title, id
"""

# Filtered native vector search ("influential originals only"). The
# recording_vec_infl index declares WITH [r.sampled_count, r.has_work,
# r.credited], so WHERE inside SEARCH filters *before* ranking and LIMIT:
# only recordings sampled at least $min_sampled times compete. On the
# committed store the >=10 pool is 13 of 8,543 recordings - the originals
# everyone sampled. Measured (bench/filtered_search.py): on ten lookups
# whose targets are influential originals, unfiltered vector search puts a
# near-duplicate first ("Amen Brother" over "Amen, Brother"); the filtered
# statement returns the original first, 10/10 hit@1 vs 4/10 unfiltered.
FILTERED_INFLUENTIAL = """
MATCH (r:Recording)
SEARCH r IN (VECTOR INDEX recording_vec_infl FOR $v WHERE r.sampled_count >= $min_sampled LIMIT $k) SCORE AS score
OPTIONAL MATCH (r)-[:BY]->(a:Artist)
RETURN r.id AS id, r.title AS title, a.name AS artist, r.first_release AS year,
       r.sampled_count AS sampled_count, score
ORDER BY score DESC, title, id
LIMIT $limit
"""

# How many recordings pass an influential-originals filter threshold.
INFLUENTIAL_POOL = """
MATCH (r:Recording)
RETURN sum(CASE WHEN r.sampled_count >= $min_sampled THEN 1 ELSE 0 END) AS n
"""

# Work-level (song) search. A Recording is one performance; the Work is the
# underlying song all its covers share. Searching Works by name is what turns
# "Hallelujah" into the whole family of versions instead of one recording.

# Fallback for stores built before the Work indexes existed.
WORK_SCAN = """
MATCH (w:Work)
WHERE toLower(w.title) CONTAINS toLower($q)
OPTIONAL MATCH (w)<-[:PERFORMED_WORK]-(r:Recording)
WITH w, count(DISTINCT r) AS versions
RETURN w.id AS id, w.title AS title, versions, 0 AS artists,
       [] AS top_artists, 0.0 AS score
ORDER BY versions DESC, title
LIMIT $limit
"""

# BM25-only Work search: the "before" path in bench/work_search.py.
WORK_BM25 = """
MATCH (w:Work)
SEARCH w IN (FULLTEXT INDEX work_title FOR $q LIMIT $limit) SCORE AS score
OPTIONAL MATCH (w)<-[:PERFORMED_WORK]-(r:Recording)
WITH w, score, count(DISTINCT r) AS versions
RETURN w.id AS id, w.title AS title, versions, 0 AS artists,
       [] AS top_artists, score
ORDER BY score DESC, versions DESC, title
LIMIT $limit
"""

# Native hybrid Work search: BM25 (literal + one-edit fuzzy) fused with the
# Work vector index, re-ranked by the engine's own cosine. Same shape as
# HYBRID_SEARCH, one layer up: a song, its version count and its artists.
_WORK_HYBRID_PREFIX = """
CALL () {
  MATCH (w:Work)
  SEARCH w IN (FULLTEXT INDEX work_title FOR $q LIMIT $k) SCORE AS score
  RETURN w.id AS id
  UNION ALL
  MATCH (w:Work)
  SEARCH w IN (FULLTEXT INDEX work_title FOR $fq LIMIT $k) SCORE AS score
  RETURN w.id AS id
  UNION ALL
  MATCH (w:Work)
  SEARCH w IN (VECTOR INDEX work_vec FOR $v LIMIT $k) SCORE AS score
  RETURN w.id AS id
}
WITH DISTINCT id
MATCH (w:Work {id: id})
WITH w, vector.similarity.cosine(w.vec, $v) AS score
OPTIONAL MATCH (w)<-[:PERFORMED_WORK]-(r:Recording)
OPTIONAL MATCH (r)-[:BY]->(a:Artist)
WITH w, score, count(DISTINCT r) AS versions, count(DISTINCT a) AS artists,
     collect(DISTINCT a.name)[0..4] AS top_artists
"""

WORK_HYBRID = _WORK_HYBRID_PREFIX + """
RETURN w.id AS id, w.title AS title, versions, artists, top_artists, score
ORDER BY score DESC, versions DESC, title
LIMIT $limit
"""

# Recorded versions of one Work (covers meet here).
WORK_VERSIONS = """
MATCH (w:Work {id: $id})<-[:PERFORMED_WORK]-(r:Recording)
OPTIONAL MATCH (r)-[:BY]->(a:Artist)
RETURN r.id AS id, r.title AS title, a.name AS artist, r.first_release AS year
ORDER BY year, title
LIMIT $limit
"""

SONG = """
MATCH (r:Recording {id: $id})
OPTIONAL MATCH (r)-[:BY]->(a:Artist)
RETURN r.id AS id, r.title AS title, a.name AS artist, r.first_release AS year, r.length AS length
"""

# Trace every sample chain from a recording to a root (a source nothing sampled).
ROOTS = """
MATCH p = (r:Recording {id: $id})-[:SAMPLES*1..8]->(root:Recording)
WHERE NOT (root)-[:SAMPLES]->(:Recording)
RETURN root.id AS id, root.title AS title, length(p) AS hops,
       [n IN nodes(p) | n.title] AS chain
ORDER BY hops DESC, title
LIMIT $limit
"""

# Everything upstream of a recording (all samples, all depths), shortest first.
ANCESTORS = """
MATCH p = (r:Recording {id: $id})-[:SAMPLES*1..8]->(src:Recording)
RETURN src.id AS id, src.title AS title, min(length(p)) AS hops
ORDER BY hops, title
LIMIT $limit
"""

# Everything downstream: recordings that sampled this one, at any depth.
DESCENDANTS = """
MATCH p = (fan:Recording)-[:SAMPLES*1..6]->(r:Recording {id: $id})
RETURN fan.id AS id, fan.title AS title, min(length(p)) AS hops
ORDER BY hops, title
LIMIT $limit
"""

# How many upstream recordings there are, and how many have artist credits.
CLEARANCE = """
MATCH (r:Recording {id: $id})
OPTIONAL MATCH (r)-[:SAMPLES*1..8]->(src:Recording)
OPTIONAL MATCH (src)-[:BY]->(a:Artist)
WITH r, count(DISTINCT src) AS sources, count(DISTINCT a) AS artists,
     count(DISTINCT CASE WHEN a IS NOT NULL THEN src END) AS credited
RETURN sources, artists, credited
"""

# Keep distinct recordings per artist, even if reachable by several paths.
CLEARANCE_ARTISTS = """
MATCH (r:Recording {id: $id})-[:SAMPLES*1..8]->(src:Recording)
MATCH (src)-[:BY]->(a:Artist)
WITH DISTINCT a, src ORDER BY src.title, src.id
RETURN a.id AS id, a.name AS artist, count(src) AS sources,
       collect({id: src.id, title: src.title}) AS recordings
ORDER BY sources DESC, artist, id
LIMIT $limit
"""

# The other side of clearance: the underlying songs (compositions). One more
# hop from each upstream recording to its Work. Counts distinct source
# recordings with a Work, distinct Works, and sources with neither an artist
# credit nor a Work (the real research gaps). Grouping by r keeps a zero row
# for a recording with no samples and returns no row for an unknown id.
CLEARANCE_GAPS = """
MATCH (r:Recording {id: $id})
OPTIONAL MATCH (r)-[:SAMPLES*1..8]->(s:Recording)
WITH DISTINCT r, s
OPTIONAL MATCH (s)-[:BY]->(a:Artist)
OPTIONAL MATCH (s)-[:PERFORMED_WORK]->(w:Work)
WITH r, s, count(DISTINCT a) AS na, count(DISTINCT w) AS nw
WITH r, sum(CASE WHEN s IS NOT NULL AND nw > 0 THEN 1 ELSE 0 END) AS with_song,
     sum(CASE WHEN s IS NOT NULL AND na = 0 AND nw = 0 THEN 1 ELSE 0 END) AS unknown
OPTIONAL MATCH (r)-[:SAMPLES*1..8]->(:Recording)-[:PERFORMED_WORK]->(w2:Work)
WITH r, with_song, unknown, count(DISTINCT w2) AS songs
RETURN with_song, songs, unknown
"""

# Upstream songs (Works) with the sampled recordings that reach them and how
# many recorded versions of each song the store holds.
CLEARANCE_SONGS = """
MATCH (r:Recording {id: $id})-[:SAMPLES*1..8]->(src:Recording)-[:PERFORMED_WORK]->(w:Work)
WITH DISTINCT w, src ORDER BY src.title, src.id
OPTIONAL MATCH (w)<-[:PERFORMED_WORK]-(v:Recording)
WITH w, src, count(DISTINCT v) AS versions
RETURN w.id AS id, w.title AS song, versions, collect({id: src.id, title: src.title}) AS recordings
ORDER BY versions DESC, song
LIMIT $limit
"""

# Covers / versions of the same underlying song (shared Work node).
COVERS = """
MATCH (r:Recording {id: $id})-[:PERFORMED_WORK]->(w:Work)<-[:PERFORMED_WORK]-(other:Recording)
WHERE other.id <> $id
OPTIONAL MATCH (other)-[:BY]->(a:Artist)
RETURN other.id AS id, other.title AS title, a.name AS artist, other.first_release AS year
ORDER BY year, title
LIMIT $limit
"""

# Shortest lineage connection between two recordings, either direction.
# The 0 lower bound matters: with *..12 a recording bridged to itself has no
# zero-length path, so ALL SHORTEST returns the shortest cycle instead (measured
# 4 hops). *0..12 returns the honest 0-hop answer for the same ids.
BRIDGE = """
MATCH p = ALL SHORTEST (a:Recording {id: $a})-[:SAMPLES*0..12]-(b:Recording {id: $b})
RETURN [n IN nodes(p) | n.title] AS chain, length(p) AS hops
LIMIT 1
"""

# Preflight for the what-if transaction: the credit must exist in this
# direction, and the anchor must be a real recording. Without these the script
# would "cut" nothing and still print equal before/after counts.
HAS_SAMPLE_EDGE = """
MATCH (a:Recording {id: $from})-[e:SAMPLES]->(b:Recording {id: $to})
RETURN count(e) AS n
"""

RECORDING_EXISTS = """
MATCH (r:Recording {id: $id})
RETURN count(r) AS n
"""

# Shared ancestors of two recordings (convergent sampling).
# Two separate MATCH clauses: Relate 1.5.0 returns nothing when both
# variable-length segments share one MATCH.
CONVERGENCE = """
MATCH (a:Recording {id: $a})-[:SAMPLES*1..8]->(x:Recording)
MATCH (x)<-[:SAMPLES*1..8]-(b:Recording {id: $b})
RETURN DISTINCT x.id AS id, x.title AS title
LIMIT $limit
"""

# The most sampled recordings in the store: the backbone of the graph.
MOST_SAMPLED = """
MATCH (src:Recording)<-[:SAMPLES]-(fan:Recording)
RETURN src.id AS id, src.title AS title, count(fan) AS fans
ORDER BY fans DESC, title
LIMIT $limit
"""

STATS = """
MATCH (n)
WITH labels(n)[0] AS label, count(*) AS c
RETURN label, c ORDER BY label
"""

# The work with the most recorded versions (a song everyone covered).
MOST_PERFORMED_WORK = """
MATCH (w:Work)<-[:PERFORMED_WORK]-(r:Recording)
RETURN w.id AS id, w.title AS title, count(r) AS versions
ORDER BY versions DESC, title
LIMIT 1
"""

# Recordings that perform one work.
WORK_RECORDINGS = """
MATCH (w:Work {id: $id})<-[:PERFORMED_WORK]-(r:Recording)
RETURN r.id AS id, r.title AS title
LIMIT $limit
"""

# The recording that borrows directly from the most others.
HEAVIEST_BORROWER = """
MATCH (r:Recording)-[:SAMPLES]->(:Recording)
RETURN r.id AS id, r.title AS title, count(*) AS direct
ORDER BY direct DESC, title
LIMIT 1
"""

# Transitive influence: how many recordings sit downstream of each root.
MOST_INFLUENTIAL = """
MATCH (root:Recording)<-[:SAMPLES*1..6]-(fan:Recording)
RETURN root.id AS id, root.title AS title, count(DISTINCT fan) AS reach
ORDER BY reach DESC, title
LIMIT $limit
"""

# The recording with the richest clearance bill (most artists upstream).
BEST_CLEARANCE = """
MATCH (r:Recording)-[:SAMPLES*1..8]->(s:Recording)
OPTIONAL MATCH (s)-[:BY]->(a:Artist)
WITH r, count(DISTINCT s) AS sources, count(DISTINCT a) AS artists
WHERE sources >= 3
RETURN r.id AS id, r.title AS title, sources, artists
ORDER BY artists DESC, sources DESC
LIMIT 1
"""

# Oldest upstream source year for one recording.
OLDEST_ROOT = """
MATCH (r:Recording {id: $id})
OPTIONAL MATCH (r)-[:SAMPLES*1..8]->(s:Recording)
WITH s
WHERE s.first_release IS NOT NULL
RETURN min(s.first_release) AS oldest
"""

# Direct sample credits of one recording.
DIRECT_SAMPLES = """
MATCH (r:Recording {id: $id})-[:SAMPLES]->(s:Recording)
RETURN s.id AS id, s.title AS title
ORDER BY title
LIMIT 10
"""

# The single deepest sample chain in the store.
LONGEST_CHAIN = """
MATCH p = (r:Recording)-[:SAMPLES*1..8]->(root:Recording)
WHERE NOT (root)-[:SAMPLES]->(:Recording)
RETURN r.id AS id, r.title AS title, root.title AS root, length(p) AS hops,
       [n IN nodes(p) | n.title] AS chain
ORDER BY hops DESC, title
LIMIT 1
"""

# Newest recordings that themselves sample something (bridge candidates).
NEWEST_CONNECTED = """
MATCH (r:Recording)-[:SAMPLES]->(:Recording)
WHERE r.first_release IS NOT NULL
RETURN r.id AS id, r.title AS title, r.first_release AS year
ORDER BY year DESC, title
LIMIT $limit
"""

# Distinct credited artists performing a work, with how many recordings each has.
WORK_ARTISTS = """
MATCH (w:Work {id: $id})<-[:PERFORMED_WORK]-(r:Recording)
OPTIONAL MATCH (r)-[:BY]->(a:Artist)
WITH a, count(r) AS versions
WHERE a IS NOT NULL
RETURN a.name AS artist, versions
ORDER BY versions DESC, artist
LIMIT $limit
"""

# Full chains for drawing the ancestor tree client-side.
ANCESTOR_PATHS = """
MATCH p = (r:Recording {id: $id})-[:SAMPLES*1..6]->(src:Recording)
RETURN [n IN nodes(p) | {id: n.id, title: n.title}] AS chain, length(p) AS hops
ORDER BY hops
LIMIT $limit
"""

# Full chains for drawing the descendant tree client-side.
DESCENDANT_PATHS = """
MATCH p = (fan:Recording)-[:SAMPLES*1..4]->(r:Recording {id: $id})
RETURN [n IN nodes(p) | {id: n.id, title: n.title}] AS chain, length(p) AS hops
ORDER BY hops
LIMIT $limit
"""

REL_STATS = """
MATCH ()-[r]->()
RETURN type(r) AS type, count(*) AS c ORDER BY type
"""

# One-statement provenance dossier. Relate's subquery expressions (COUNT { },
# COLLECT { }) and a scoped CALL subquery answer seven connected questions
# about one recording in a single engine round trip: upstream sources,
# credited artists, underlying songs, roots, downstream reach, uncredited
# sources, deepest chain, and the first few sample/song/artist names. Each
# subquery is correlated on the outer `r`, so no branch multiplies another's
# rows (the old path issued six separate statements and stitched them in
# Python). `artist_names[0]` keeps exactly one row per recording.
DOSSIER = """
MATCH (r:Recording {id: $id})
CALL (r) { MATCH p = (r)-[:SAMPLES*1..8]->(:Recording) RETURN max(length(p)) AS deepest }
OPTIONAL MATCH (r)-[:BY]->(artist:Artist)
WITH r, deepest, collect(DISTINCT artist.name) AS artist_names
RETURN r.id AS id, r.title AS title, artist_names[0] AS artist,
       r.first_release AS year, r.sampled_count AS sampled_count,
       COUNT { MATCH (r)-[:SAMPLES*1..8]->(s:Recording) RETURN DISTINCT s } AS sources,
       COUNT { MATCH (r)-[:SAMPLES*1..8]->(:Recording)-[:BY]->(a:Artist) RETURN DISTINCT a } AS artists,
       COUNT { MATCH (r)-[:SAMPLES*1..8]->(:Recording)-[:PERFORMED_WORK]->(w:Work) RETURN DISTINCT w } AS songs,
       COUNT { MATCH (r)-[:SAMPLES*1..8]->(s:Recording) WHERE NOT (s)-[:SAMPLES]->(:Recording) RETURN DISTINCT s } AS roots,
       COUNT { MATCH (fan:Recording)-[:SAMPLES*1..6]->(r) RETURN DISTINCT fan } AS descendants,
       COUNT { MATCH (r)-[:SAMPLES*1..8]->(s:Recording)
               WHERE NOT (s)-[:BY]->(:Artist) AND NOT (s)-[:PERFORMED_WORK]->(:Work)
               RETURN DISTINCT s } AS unknown_sources,
       deepest,
       COLLECT { MATCH (r)-[:SAMPLES*1..8]->(s:Recording)
                 RETURN DISTINCT s.title ORDER BY s.title LIMIT 5 } AS top_sources,
       COLLECT { MATCH (r)-[:SAMPLES*1..8]->(:Recording)-[:PERFORMED_WORK]->(w:Work)
                 WITH DISTINCT w RETURN w.title ORDER BY w.title LIMIT 5 } AS top_songs,
       COLLECT { MATCH (r)-[:SAMPLES*1..8]->(:Recording)-[:BY]->(a:Artist)
                 RETURN DISTINCT a.name ORDER BY a.name LIMIT 5 } AS top_artists
"""

# Per-source clearance evidence: every upstream recording of one anchor, with
# its shortest hop count, how many recordings sample it directly
# (`sampled_count`, computed by the builder) and two evidence flags - does it
# carry an artist credit (`has_artist`), does it link to an underlying song
# (`has_work`). Partitioning these rows gives the four-way explanation the
# clearance card only counted before: credited+song, artist-only, song-only,
# and GHOSTS (neither). Ordering by sampled_count DESC is the research queue:
# a ghost sampled by many recordings is worth resolving first. The WITH
# barrier pattern follows CLEARANCE_GAPS (Relate 1.5.0 ignores WHERE after
# OPTIONAL MATCH). Probed on 1.5.0: Blow My Speakers Up (39 sources) partitions
# 9 both / 0 artist-only / 18 song-only / 12 neither, and the neither count
# equals DOSSIER.unknown_sources exactly.
UPSTREAM_EVIDENCE = """
MATCH p = (r:Recording {id: $id})-[:SAMPLES*1..8]->(s:Recording)
WITH s, min(length(p)) AS hops
OPTIONAL MATCH (s)-[:BY]->(a:Artist)
OPTIONAL MATCH (s)-[:PERFORMED_WORK]->(w:Work)
WITH s, hops, count(DISTINCT a) AS na, count(DISTINCT w) AS nw
RETURN s.id AS id, s.title AS title, hops,
       s.sampled_count AS sampled_count,
       CASE WHEN na > 0 THEN 1 ELSE 0 END AS has_artist,
       CASE WHEN nw > 0 THEN 1 ELSE 0 END AS has_work
ORDER BY sampled_count DESC, hops, title
LIMIT $limit
"""

# Runs inside a transaction: cut one sample credit, measure, roll back, re-measure.
# OPTIONAL MATCH keeps the aggregate row when the cut removes the only path.
WHATIF = """
.begin
MATCH (a:Recording {id: $from})-[e:SAMPLES]->(b:Recording {id: $to}) DELETE e;
MATCH (r:Recording {id: $anchor})
OPTIONAL MATCH (r)-[:SAMPLES*1..8]->(s:Recording)
RETURN 'after' AS step, count(DISTINCT s) AS sources;
.rollback
MATCH (r:Recording {id: $anchor})
OPTIONAL MATCH (r)-[:SAMPLES*1..8]->(s:Recording)
RETURN 'restored' AS step, count(DISTINCT s) AS sources;
"""
