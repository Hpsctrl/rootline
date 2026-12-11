"""Rootline as connected context for AI agents, through Relate's own MCP server.

    python -m rootline.agent            # print what an MCP agent sees
    python -m rootline.agent --config   # print an MCP host config for this repo

`relate serve --mcp stdio` exposes the committed store to any MCP host
(newline-delimited JSON-RPC on stdin/stdout). This module is a tiny keyless
MCP client: it starts that server (read-only, in memory), lists its tools, and asks the
same multi-hop lineage questions the app asks, so you can see exactly what an
agent gets back. No LLM and no network are involved.
"""
import json
import queue
import subprocess
import sys
import threading

from . import queries, relate

DEMO = "bccaafb3-83a7-406e-aaf7-a03408122e3c"   # Blow My Speakers Up
THINK = "627d6732-e616-41d8-86cd-69d97c2c4d1d"  # Think (About It)
AMEN = "61ef31c0-d65b-4d76-b9bb-80eec6e107de"   # Amen, Brother


def server_command(database=None):
    """The exact command an MCP host should launch (stdio).

    `--database :memory: --load <store>` copies the committed store into a
    read-only in-memory graph and releases the file. Unlike `--database <store>
    --read-only`, which keeps a lock that makes writers (verify, what-if) fail
    with exit 5 "storage locked", this lets an agent stay connected while the
    app keeps working. Writes over MCP are refused either way.
    """
    return [relate.relate_bin(), "serve", "--database", ":memory:",
            "--load", str(database or relate.DEFAULT_DB), "--mcp", "stdio"]


class McpError(RuntimeError):
    pass


class McpClient:
    """Minimal MCP stdio client: one request at a time, bounded waits."""

    def __init__(self, database=None, timeout=30, command=None, cwd=None):
        self.timeout = timeout
        self._next = 0
        self.proc = subprocess.Popen(command or server_command(database), stdin=subprocess.PIPE,
                                     stdout=subprocess.PIPE, stderr=subprocess.PIPE, cwd=cwd,
                                     text=True, encoding="utf-8", errors="replace")
        self._lines = queue.Queue()
        threading.Thread(target=self._pump, daemon=True).start()
        threading.Thread(target=self.proc.stderr.read, daemon=True).start()
        init = self.request("initialize", {
            "protocolVersion": "2025-06-18", "capabilities": {},
            "clientInfo": {"name": "rootline-agent-check", "version": "1"}})
        self.server_info = init.get("serverInfo", {})
        self._send({"jsonrpc": "2.0", "method": "notifications/initialized"})

    def _pump(self):
        for line in self.proc.stdout:
            if line.strip():
                self._lines.put(line)
        self._lines.put(None)

    def _send(self, message):
        self.proc.stdin.write(json.dumps(message) + "\n")
        self.proc.stdin.flush()

    def request(self, method, params=None):
        self._next += 1
        self._send({"jsonrpc": "2.0", "id": self._next, "method": method, "params": params or {}})
        while True:
            try:
                line = self._lines.get(timeout=self.timeout)
            except queue.Empty:
                raise McpError(f"no MCP response to {method} within {self.timeout}s")
            if line is None:
                raise McpError(f"MCP server exited during {method}")
            message = json.loads(line)
            if message.get("id") != self._next:
                continue  # a notification or log line from the server
            if "error" in message:
                raise McpError(f"{method}: {message['error']}")
            return message["result"]

    def tools(self):
        return [tool["name"] for tool in self.request("tools/list")["tools"]]

    def call(self, name, arguments):
        """Return (is_error, payload). payload is parsed JSON when possible."""
        result = self.request("tools/call", {"name": name, "arguments": arguments})
        text = "".join(c.get("text", "") for c in result.get("content", []))
        try:
            payload = json.loads(text)
        except ValueError:
            payload = text
        return bool(result.get("isError")), payload

    def cypher(self, statement, **parameters):
        is_error, payload = self.call("read_cypher", {"statement": statement,
                                                      "parameters": parameters})
        if is_error:
            raise McpError(str(payload))
        return payload["rows"]

    def close(self):
        try:
            self.proc.stdin.close()
            self.proc.wait(timeout=self.timeout)
        except Exception:
            self.proc.kill()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


def session(database=None):
    """Ask the store the demo questions over MCP. Returns a dict of answers."""
    with McpClient(database) as mcp:
        answers = {"server": mcp.server_info, "tools": mcp.tools()}
        _, schema = mcp.call("get_schema", {"sample_size": -1})
        answers["schema"] = schema
        answers["song"] = mcp.cypher(queries.SONG, id=DEMO)
        answers["clearance"] = mcp.cypher(queries.CLEARANCE, id=DEMO)
        answers["artists"] = mcp.cypher(queries.CLEARANCE_ARTISTS, id=DEMO, limit=20)
        answers["gaps"] = mcp.cypher(queries.CLEARANCE_GAPS, id=DEMO)
        answers["songs"] = mcp.cypher(queries.CLEARANCE_SONGS, id=DEMO, limit=100)
        answers["bridge"] = mcp.cypher(queries.BRIDGE, a=THINK, b=AMEN)
        answers["write"] = mcp.call("read_cypher", {
            "statement": "CREATE (:Recording {id: 'agent-was-here'})"})
        answers["after_write"] = mcp.cypher(
            "MATCH (r:Recording {id: 'agent-was-here'}) RETURN count(r) AS n")
    return answers


def host_config(database=None):
    command = server_command(database)
    return {"mcpServers": {"rootline": {"command": command[0], "args": command[1:]}}}


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if "--config" in argv:
        print(json.dumps(host_config(), indent=2))
        return 0
    print("ROOTLINE over MCP - what an AI agent sees")
    shown = server_command()[1:]
    try:
        shown[4] = relate.DEFAULT_DB.relative_to(relate.ROOT).as_posix()
    except ValueError:
        pass
    print("server: relate " + " ".join(shown))
    a = session()
    print(f"connected: {a['server'].get('name')} {a['server'].get('version')}")
    print("tools: " + ", ".join(a["tools"]))
    labels = [k for k, v in a["schema"].items() if isinstance(v, dict) and v.get("type") == "node"]
    print("schema labels: " + ", ".join(f"{k} ({a['schema'][k].get('count')})" for k in sorted(labels)))
    title = a["song"][0]["title"] if a["song"] else DEMO
    c = a["clearance"][0]
    print()
    print(f"Q: What does '{title}' stand on, and who is credited?")
    print(f"A: {c['sources']} upstream recordings (up to 8 SAMPLES hops); "
          f"{c['credited']} have an artist credit, {c['sources'] - c['credited']} do not.")
    for row in a["artists"]:
        names = ", ".join(r["title"] for r in row["recordings"])
        print(f"   {row['artist']} ({row['sources']}): {names}")
    g = (a["gaps"] or [{}])[0]
    print(f"   composition side: {g.get('with_song', 0)} of those sources link to a Work "
          f"({g.get('songs', 0)} distinct songs); {g.get('unknown', 0)} have neither a credit nor a song.")
    if a["songs"]:
        print(f"   most recorded upstream song: {a['songs'][0]['song']} ({a['songs'][0]['versions']} versions)")
    print()
    print("Q: How is 'Think (About It)' connected to 'Amen, Brother'?")
    b = a["bridge"][0]
    print(f"A: {b['hops']} hop(s): " + "  ~  ".join(b["chain"]))
    print()
    print("Q: (agent tries to write) CREATE (:Recording {id: 'agent-was-here'})")
    is_error, message = a["write"]
    status = "refused" if is_error else "ACCEPTED"
    print(f"A: {status}: {message}; matching nodes afterwards: {a['after_write'][0]['n']}")
    print("Credits are research leads, not rights-holder information or permission.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
