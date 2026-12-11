"""Print the PROFILE plan of the native hybrid query as JSON.

Used by verify.ps1 / verify.py to assert that the hybrid search really uses
Relate's vector index (VectorScanMatrix in the plan) rather than a Python-side
similarity computation. Also handy when inspecting the query yourself:

    python -m rootline.hybrid_probe
"""
import json
import sys

from . import queries, relate, search


def main():
    database = sys.argv[1] if len(sys.argv) > 1 else None
    params = search.hybrid_params("blow my speakers up", 5)
    env = relate.query_envelope("PROFILE " + queries.HYBRID_SEARCH,
                                params=params, database=database)
    print(json.dumps(env.get("plan"), ensure_ascii=False))


if __name__ == "__main__":
    main()
