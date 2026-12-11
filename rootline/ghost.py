"""Ghosts: name the missing links behind a clearance card.

The dossier and clearance reports *count* sources with neither an artist
credit nor an underlying song ("12 unknown") but never name them - a judge
cannot act on a count. This module partitions every upstream recording by
the evidence it actually carries (queries.UPSTREAM_EVIDENCE) and returns the
neither-evidence recordings as a prioritised research queue: most-sampled
first (resolving one ghost clears it for every recording downstream of it),
then closest to the anchor.

    python -m rootline.cli ghost <recording-id>          # human list
    python -m rootline.cli ghost <recording-id> --json   # partition + ghosts

bench/ghost.py proves the partition on three anchors: the four categories
sum to the dossier's source count and the ghost count equals its
unknown_sources, for every anchor.
"""
from . import queries, relate


def category(row):
    """Evidence category of one upstream source row."""
    if row.get("has_artist") and row.get("has_work"):
        return "both"
    if row.get("has_artist"):
        return "artist_only"
    if row.get("has_work"):
        return "song_only"
    return "neither"


def ghosts(recording_id, database=None, limit=500):
    """Partition one recording's upstream sources and name its ghosts.

    Returns a dict: sources (total), both/artist_only/song_only/neither counts
    (they sum to sources), and ghosts - the neither rows, each annotated with
    category, already ordered sampled_count DESC, hops, title by the query.
    """
    rows = relate.query(queries.UPSTREAM_EVIDENCE,
                        {"id": recording_id, "limit": limit}, database=database)
    result = {"sources": len(rows), "both": 0, "artist_only": 0,
              "song_only": 0, "neither": 0, "ghosts": []}
    for row in rows:
        cat = category(row)
        result[cat] += 1
        if cat == "neither":
            result["ghosts"].append({**row, "category": cat})
    return result


def format_ghosts(title, result):
    """Human-readable lines for one ghost partition (CLI output)."""
    lines = [
        f"{title}: {result['sources']} upstream source(s) explained",
        f"    credited + song ........ {result['both']}",
        f"    artist only ............ {result['artist_only']}",
        f"    song only .............. {result['song_only']}",
        f"    GHOSTS (neither) ....... {result['neither']}",
    ]
    if result["ghosts"]:
        lines.append("    research queue (most-sampled ghost first):")
        for i, g in enumerate(result["ghosts"], 1):
            lines.append(
                f"    {i:>2}. {g['title']}  ({g['hops']} hop(s), "
                f"sampled {g['sampled_count']}x)  {g['id']}")
    lines.append("    A ghost is a research lead to resolve, not a rights determination.")
    return lines
