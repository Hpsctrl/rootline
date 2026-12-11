"""Check the committed store through Relate's own MCP server (stdio, read-only).

    python tests/mcp_smoke.py

Starts `relate serve --database :memory: --load store/rootline.rl --mcp stdio`,
speaks MCP JSON-RPC to it, and asserts the answers an agent would get.
Exit code is non-zero on any failure.
"""
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from rootline import agent  # noqa: E402


def main():
    a = agent.session()
    assert a["server"].get("name") == "relate-mcp", a["server"]
    assert {"read_cypher", "get_schema"} <= set(a["tools"]), a["tools"]
    print("PASS  MCP handshake: relate-mcp exposes read_cypher and get_schema")

    schema = a["schema"]
    assert schema["Recording"]["count"] == 8543, schema["Recording"]
    assert schema["Artist"]["count"] == 1194 and schema["Work"]["count"] == 458
    assert {"SAMPLES", "BY", "PERFORMED_WORK"} <= set(schema["Recording"]["relationships"])
    print("PASS  get_schema reports the committed labels, counts and relationships")

    assert a["song"][0]["title"] == "Blow My Speakers Up", a["song"]
    assert a["clearance"] == [{"sources": 39, "artists": 8, "credited": 9}], a["clearance"]
    james = a["artists"][0]
    assert james["artist"] == "James Brown" and james["sources"] == 2, james
    assert {r["title"] for r in james["recordings"]} == {"Funky Drummer", "The Payback"}
    assert len(a["artists"]) == 8, a["artists"]
    print("PASS  multi-hop clearance over MCP: 39 sources, 8 artists, 9 credited")

    assert a["gaps"] == [{"with_song": 27, "songs": 27, "unknown": 12}], a["gaps"]
    assert len(a["songs"]) == 27, len(a["songs"])
    top = a["songs"][0]
    assert top["song"] == "Shake It Off" and top["versions"] == 86, top
    print("PASS  composition side over MCP: 27 songs, 12 gaps, Shake It Off has 86 versions")

    bridge = a["bridge"][0]
    assert bridge["hops"] == 2 and bridge["chain"][0] == "Think (About It)", bridge
    assert bridge["chain"][-1] == "Amen, Brother", bridge
    print("PASS  ALL SHORTEST path over MCP: 2 hops")

    is_error, _ = a["write"]
    assert is_error, a["write"]
    assert a["after_write"] == [{"n": 0}], a["after_write"]
    print("PASS  write statement refused; store unchanged")

    # An agent staying connected must not lock the app out of its own store.
    # Use a scratch copy so the committed file is never opened for writing here.
    with tempfile.TemporaryDirectory() as tmp:
        copy = Path(tmp) / "rootline.rl"
        shutil.copyfile(agent.relate.DEFAULT_DB, copy)
        with agent.McpClient(copy) as mcp:
            assert mcp.cypher("MATCH (w:Work) RETURN count(w) AS n") == [{"n": 458}]
            writer = subprocess.run(
                [agent.relate.relate_bin(), "query", "MATCH (w:Work) RETURN count(w) AS n",
                 "--database", str(copy), "--mode", "jsonl"],
                capture_output=True, text=True, encoding="utf-8", errors="replace")
            assert writer.returncode == 0 and '"n":458' in writer.stdout.replace(" ", ""), (
                writer.returncode, writer.stdout, writer.stderr)
    print("PASS  store stays writable for the app while an MCP agent is connected")
    print("MCP SMOKE PASSED")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:  # report any failure with a non-zero exit
        print(f"MCP SMOKE FAILED: {exc!r}")
        raise SystemExit(1)
