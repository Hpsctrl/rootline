"""One-statement provenance dossier for a recording.

Seven connected questions - upstream sources, credited artists, underlying
songs, roots, downstream reach, uncredited sources, deepest chain - answered
by a single Cypher statement (queries.DOSSIER) using Relate's subquery
expressions (COUNT { }, COLLECT { }) and a scoped CALL subquery. The older
path issued six statements and stitched their rows together in Python; this
module is the one-round-trip replacement, and bench/dossier.py measures both
paths on the committed store.
"""
from . import queries, relate


def dossier(recording_id, database=None):
    """Return the dossier row for one recording, or {} when it does not exist."""
    rows = relate.query(queries.DOSSIER, {"id": recording_id}, database=database)
    return rows[0] if rows else {}


def format_card(row):
    """Human-readable lines for one dossier row (CLI and demo output)."""
    if not row:
        return ["No such recording in the store."]

    def names(values, empty):
        values = [v for v in (values or []) if v]
        return ", ".join(values) if values else empty

    lines = [
        f"{row['title']}  -  {row['artist'] or 'Unknown artist'}  ({row['year'] or 'year unknown'})",
        f"  id: {row['id']}",
        "",
        "  upstream",
        f"    source recordings ......... {row['sources']}",
        f"    distinct credited artists  {row['artists']}",
        f"    underlying songs (Works) . {row['songs']}",
        f"    roots (nothing sampled) .. {row['roots']}",
        f"    deepest chain ............ {row['deepest'] or 0} hop(s)",
        f"    sources with no credit ... {row['unknown_sources']}",
        "",
        "  downstream",
        f"    recordings that sampled this (6 hops) ... {row['descendants']}",
        "",
        f"  a few upstream recordings: {names(row['top_sources'], 'none')}",
        f"  a few upstream songs:      {names(row['top_songs'], 'none')}",
        f"  a few upstream artists:    {names(row['top_artists'], 'none')}",
        "",
        "  Credits are research leads, not rights-holder information or permission.",
    ]
    return lines
