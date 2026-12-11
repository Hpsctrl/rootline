"""Measured proof for the ghost (missing-link) explainer (Turn 16).

Before this capability the clearance card only *counted* upstream sources
with neither an artist credit nor an underlying song - for Blow My Speakers
Up, "12 unknown" - and `clearance --list` named the credited artists and
songs but zero of the unknowns. queries.UPSTREAM_EVIDENCE returns every
upstream source with its credit/song evidence flags in one statement;
rootline/ghost.py partitions them and names the ghosts as a research queue
(most-sampled first).

This bench runs on three anchors with ghosts, asserts against the committed
store that the partition is exact - the four categories sum to the dossier's
source count and the ghost count equals its unknown_sources - and reports
how many ghosts are now named (before: 0 named, count only) plus the median
wall time of the one statement.

Run:  python bench/ghost.py   (exit 0 only if all assertions hold)
"""
import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from rootline import dossier, ghost, relate  # noqa: E402

DB = ROOT / "store" / "rootline.rl"
REPEATS = 3

ANCHORS = [
    "bccaafb3-83a7-406e-aaf7-a03408122e3c",   # Blow My Speakers Up: 39 sources, 12 ghosts
    "05a40e9f-080d-424b-b8ba-689818b223d5",   # This Is the Remix: 45 sources, 36 ghosts
    "5611aa4c-1ddd-4044-b573-3344405e8536",   # Get It Get It: 37 sources, 11 ghosts
]


def median_wall(fn):
    walls = []
    for _ in range(REPEATS):
        started = time.perf_counter()
        fn()
        walls.append((time.perf_counter() - started) * 1000)
    return statistics.median(walls)


def main():
    print(f"store: {DB}\n")
    failures = []
    named_before, named_after = 0, 0
    walls = []
    for rid in ANCHORS:
        row = dossier.dossier(rid, DB)
        result = ghost.ghosts(rid, DB)
        wall = median_wall(lambda: ghost.ghosts(rid, DB))
        walls.append(wall)
        total = (result["both"] + result["artist_only"]
                 + result["song_only"] + result["neither"])
        title = row.get("title") or rid
        print(f"{title[:37]:<38} sources {result['sources']:>3} "
              f"(both {result['both']}, artist-only {result['artist_only']}, "
              f"song-only {result['song_only']}, ghosts {result['neither']})  "
              f"median wall {wall:.0f} ms")
        if total != row.get("sources"):
            failures.append(f"{title}: partition sums to {total}, dossier says {row.get('sources')}")
        if result["neither"] != row.get("unknown_sources"):
            failures.append(f"{title}: ghosts {result['neither']} != "
                            f"dossier unknown_sources {row.get('unknown_sources')}")
        if len(result["ghosts"]) != result["neither"]:
            failures.append(f"{title}: ghost list {len(result['ghosts'])} != count {result['neither']}")
        named_after += len(result["ghosts"])
        if result["ghosts"]:
            top = result["ghosts"][0]
            print(f"    top of the research queue: {top['title']} "
                  f"({top['hops']} hop(s), sampled {top['sampled_count']}x)")

    print(f"\nghosts named: {named_before} (count only, clearance/dossier) "
          f"-> {named_after} across {len(ANCHORS)} anchors")
    print(f"median wall per anchor (one statement, CLI): {statistics.median(walls):.0f} ms")
    if named_after <= named_before:
        failures.append("no ghosts were named")

    if failures:
        print("\nFAIL:")
        for failure in failures:
            print(f"  - {failure}")
        return 1
    print("\nGHOST BENCH PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
