// Rootline schema - Relate by Neo4j (openCypher)
//
// NODES
//   (:Recording {id, title, first_release, length, sampled_count, has_work,
//                credited, vec})  one recording (a performance). sampled_count =
//                direct SAMPLES in-degree, has_work = links to a Work,
//                credited = has a BY artist; all three computed by the builder
//                from the seed edges and filterable via recording_vec_infl.
//   (:Artist    {id, name, vec})                         performer credit
//   (:Work      {id, title, vec})                       the underlying song (covers meet here)
//
// RELATIONSHIPS
//   (:Recording)-[:SAMPLES]->(:Recording)              A samples B
//   (:Recording)-[:REMIX_OF|MASHUP_OF|EDIT_OF|DJ_MIX_OF|MEDLEY_OF]->(:Recording)
//   (:Recording)-[:BY]->(:Artist)                      performer credit
//   (:Recording)-[:PERFORMED_WORK]->(:Work)            this recording is a version of the song
//
// The same statements the loader runs (rootline/build.py creates these after loading):
CREATE INDEX recording_id FOR (n:Recording) ON (n.id);
CREATE INDEX artist_id FOR (n:Artist) ON (n.id);
CREATE INDEX work_id FOR (n:Work) ON (n.id);
// Native BM25 full-text indexes power ranked, typo-tolerant search (SEARCH ...
// SCORE). Punctuation and word order stop mattering; `~1` allows one edit.
// `standard-folding` folds accents to ASCII on both sides, so "beyonce" and
// "jurgens" find Beyoncé and Udo Jürgens (measured in bench/filtered_search.py:
// folded HIT where the CONTAINS scan misses, ASCII queries unaffected).
CREATE FULLTEXT INDEX recording_title IF NOT EXISTS FOR (r:Recording) ON EACH [r.title]
  OPTIONS {indexConfig: {`fulltext.analyzer`: 'standard-folding'}};
CREATE FULLTEXT INDEX artist_name IF NOT EXISTS FOR (a:Artist) ON EACH [a.name]
  OPTIONS {indexConfig: {`fulltext.analyzer`: 'standard-folding'}};
CREATE FULLTEXT INDEX work_title IF NOT EXISTS FOR (w:Work) ON EACH [w.title]
  OPTIONS {indexConfig: {`fulltext.analyzer`: 'standard-folding'}};
// Native vector indexes over deterministic offline fingerprints. `vec` is a
// 64-dimensional signed character-n-gram hash of the title/name, computed by
// rootline/fingerprint.py from the committed seed: no model, network or key.
CREATE VECTOR INDEX recording_vec IF NOT EXISTS FOR (r:Recording) ON (r.vec)
  OPTIONS {indexConfig: {`vector.dimensions`: 64}};
CREATE VECTOR INDEX artist_vec IF NOT EXISTS FOR (a:Artist) ON (a.vec)
  OPTIONS {indexConfig: {`vector.dimensions`: 64}};
CREATE VECTOR INDEX work_vec IF NOT EXISTS FOR (w:Work) ON (w.vec)
  OPTIONS {indexConfig: {`vector.dimensions`: 64}};
// Filtered vector search: WITH declares the derived properties a SEARCH may
// filter on; WHERE inside SEARCH applies before ranking/LIMIT. Only 13 of
// 8,543 recordings are sampled 10+ times, so "influential originals" search
// never ranks the other 8,530. Measured hit@1 4/10 -> 10/10 on influential
// targets (bench/filtered_search.py), with measured misses on controls.
CREATE VECTOR INDEX recording_vec_infl IF NOT EXISTS FOR (r:Recording) ON (r.vec)
  WITH [r.sampled_count, r.has_work, r.credited]
  OPTIONS {indexConfig: {`vector.dimensions`: 64}};
//
// Hybrid search (one statement, six native index searches) collects candidate
// ids from literal/fuzzy BM25 and both vector indexes, then re-ranks them with
// the engine's own vector.similarity.cosine - see rootline/queries.py. Work
// search uses the same shape one layer up: work_title BM25 + work_vec.
//
// Why a graph: the product questions are transitive closure (all ancestors),
// shortest path (bridge between two songs), convergence (shared ancestors),
// and shared-identity joins (covers via Work) - path problems, not column lookups.
