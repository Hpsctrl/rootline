"""Check Rootline's own domain MCP server: 9 tools, real multi-hop answers.

    python tests/mcp_domain.py [--db store/rootline.rl]

Launches `python -m rootline.mcp_server` (stdio JSON-RPC), speaks MCP to it,
and asserts each domain tool answers what the app answers. The server holds
one native HTTP Query API process open for the session. Exit code 1 on any
mismatch.
"""
import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from rootline import agent, relate  # noqa: E402

DEMO = "bccaafb3-83a7-406e-aaf7-a03408122e3c"   # Blow My Speakers Up
THINK = "627d6732-e616-41d8-86cd-69d97c2c4d1d"  # Think (About It)
AMEN = "61ef31c0-d65b-4d76-b9bb-80eec6e107de"   # Amen, Brother
EXPECTED = {"search", "song", "clearance", "bridge", "lineage", "roots", "works", "versions", "stats"}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=str(relate.DEFAULT_DB))
    args = ap.parse_args()
    db = Path(args.db)
    if not db.exists():
        print(f"FAIL: store not found: {db}")
        return 1

    command = [sys.executable, "-m", "rootline.mcp_server", "--db", str(db)]
    with agent.McpClient(command=command, cwd=str(ROOT)) as mcp:
        assert mcp.server_info.get("name") == "rootline", mcp.server_info
        tools = set(mcp.tools())
        assert EXPECTED <= tools, tools
        print(f"PASS  domain MCP handshake: rootline exposes {len(EXPECTED)} tools")

        ok, hits = mcp.call("search", {"query": "the pay back", "limit": 5})
        assert not ok and hits["mode"] == "hybrid", hits
        assert any(h["title"] == "The Payback" for h in hits["hits"]), hits["hits"]
        print("PASS  search: hybrid rescues the split compound 'the pay back'")

        ok, song = mcp.call("song", {"recording_id": AMEN})
        assert not ok and song["recording"][0]["title"] == "Amen, Brother", song
        print("PASS  song: id -> Amen, Brother")

        ok, report = mcp.call("clearance", {"recording_id": DEMO, "limit": 100})
        assert not ok, report
        assert report["summary"] == {"sources": 39, "artists": 8, "credited": 9}, report["summary"]
        assert report["gaps"][0]["unknown"] == 12, report["gaps"]
        assert len(report["songs"]) == 27, len(report["songs"])
        print("PASS  clearance: 39 sources, 8 artists, 27 songs, 12 gaps")

        ok, path = mcp.call("bridge", {"a": THINK, "b": AMEN})
        assert not ok and path["path"][0]["hops"] == 2, path
        print("PASS  bridge: Think (About It) ~ Amen, Brother is 2 hops")

        ok, up = mcp.call("lineage", {"recording_id": DEMO, "limit": 200})
        assert not ok and up["direction"] == "upstream", up
        assert len(up["nodes"]) >= 39 and any(n["title"] == "Amen, Brother" for n in up["nodes"]), up["nodes"][:3]
        print(f"PASS  lineage: {len(up['nodes'])} upstream nodes, Amen, Brother among them")

        ok, roots = mcp.call("roots", {"recording_id": DEMO, "limit": 5})
        assert not ok and roots["roots"], roots
        print(f"PASS  roots: {len(roots['roots'])} root chain(s)")

        ok, works = mcp.call("works", {"query": "hallelujah", "limit": 3})
        assert not ok and works["works"], works
        top = works["works"][0]
        assert top["title"] == "Hallelujah" and top["versions"] == 100, top
        print("PASS  works: Hallelujah resolves to the 100-version family")

        ok, versions = mcp.call("versions", {"work_id": top["id"], "limit": 5})
        assert not ok and len(versions["versions"]) == 5, versions
        print("PASS  versions: the family lists its recorded versions")

        ok, stats = mcp.call("stats", {})
        assert not ok and {r["label"] for r in stats["nodes"]} == {"Artist", "Recording", "Work"}, stats
        print("PASS  stats: all three labels present")

        ok, err = mcp.call("search", {})
        assert ok and "missing required argument" in err, (ok, err)
        ok, err = mcp.call("no_such_tool", {})
        assert ok and "unknown tool" in err, (ok, err)
        print("PASS  bad input is a tool error, not a crash")

    print("MCP DOMAIN PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
