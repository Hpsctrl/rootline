"""Rootline as an MCP server: domain tools over one open Relate store.

    python -m rootline.mcp_server [--db store/rootline.rl]
    python -m rootline.agent --config   # a host config for Relate's own server

Newline-delimited JSON-RPC over stdin/stdout (MCP stdio transport), no keys and
no network. Unlike Relate's generic `read_cypher`/`get_schema` surface, these
tools answer the app's own questions directly: ranked search, clearance,
bridge, lineage, song family. One `relate serve --http` process holds the store
open for the whole session (rootline/relate.py), so each tool call is
milliseconds, and nothing can write.
"""
import argparse
import json
import sys
from pathlib import Path

from . import queries, relate, search

PROTOCOL = "2025-06-18"
SERVER = {"name": "rootline", "version": "1.0"}

TOOLS = [
    {
        "name": "search",
        "description": "Ranked, typo-tolerant search over recordings and artists "
                       "(native BM25 + vector hybrid). Returns the best matches.",
        "inputSchema": {"type": "object", "properties": {
            "query": {"type": "string", "description": "song or artist text, typos allowed"},
            "limit": {"type": "integer", "minimum": 1, "maximum": 50, "default": 5}},
            "required": ["query"]},
    },
    {
        "name": "song",
        "description": "One recording by id: title, artist, first release, length.",
        "inputSchema": {"type": "object", "properties": {
            "recording_id": {"type": "string"}}, "required": ["recording_id"]},
    },
    {
        "name": "clearance",
        "description": "Two-sided clearance research for a recording: upstream sources, "
                       "credited artists, underlying songs, and what is still unknown.",
        "inputSchema": {"type": "object", "properties": {
            "recording_id": {"type": "string"},
            "limit": {"type": "integer", "minimum": 1, "maximum": 100, "default": 20}},
            "required": ["recording_id"]},
    },
    {
        "name": "bridge",
        "description": "Shortest sample-lineage path between two recordings (hops + chain).",
        "inputSchema": {"type": "object", "properties": {
            "a": {"type": "string"}, "b": {"type": "string"}}, "required": ["a", "b"]},
    },
    {
        "name": "lineage",
        "description": "Upstream sources or downstream borrowers of a recording, shortest first.",
        "inputSchema": {"type": "object", "properties": {
            "recording_id": {"type": "string"},
            "direction": {"type": "string", "enum": ["upstream", "downstream"], "default": "upstream"},
            "limit": {"type": "integer", "minimum": 1, "maximum": 200, "default": 20}},
            "required": ["recording_id"]},
    },
    {
        "name": "roots",
        "description": "Sample chains from a recording back to roots (recordings nothing sampled).",
        "inputSchema": {"type": "object", "properties": {
            "recording_id": {"type": "string"},
            "limit": {"type": "integer", "minimum": 1, "maximum": 50, "default": 10}},
            "required": ["recording_id"]},
    },
    {
        "name": "works",
        "description": "Search the underlying songs (Works): each with its recorded-version "
                       "and artist counts. One song name returns the whole cover family.",
        "inputSchema": {"type": "object", "properties": {
            "query": {"type": "string"},
            "limit": {"type": "integer", "minimum": 1, "maximum": 20, "default": 5}},
            "required": ["query"]},
    },
    {
        "name": "versions",
        "description": "Every recorded version of one Work (covers meet at the Work node).",
        "inputSchema": {"type": "object", "properties": {
            "work_id": {"type": "string"},
            "limit": {"type": "integer", "minimum": 1, "maximum": 100, "default": 20}},
            "required": ["work_id"]},
    },
    {
        "name": "stats",
        "description": "Store inventory: nodes per label and relationships per type.",
        "inputSchema": {"type": "object", "properties": {}},
    },
]


def _need(args, key, kind=str):
    if key not in args or args[key] in (None, ""):
        raise ValueError(f"missing required argument: {key}")
    value = args[key]
    if kind is int:
        try:
            value = int(value)
        except (TypeError, ValueError):
            raise ValueError(f"{key} must be an integer") from None
        if value < 1:
            raise ValueError(f"{key} must be >= 1")
    return value


def _bounded(args, key, default, maximum):
    value = args.get(key, default)
    value = int(value) if value is not None else default
    if value < 1:
        raise ValueError(f"{key} must be >= 1")
    return min(value, maximum)


def call_tool(name, args, database=None):
    """Run one domain tool. Returns a JSON-able payload; raises on bad input."""
    if name == "search":
        rows, mode = search.hybrid(_need(args, "query"), _bounded(args, "limit", 5, 50), database)
        return {"mode": mode, "count": len(rows), "hits": rows}
    if name == "song":
        return {"recording": relate.query(queries.SONG, {"id": _need(args, "recording_id")},
                                          database=database)}
    if name == "clearance":
        rid = _need(args, "recording_id")
        limit = _bounded(args, "limit", 20, 100)
        summary = relate.query(queries.CLEARANCE, {"id": rid}, database=database)
        if not summary or not summary[0]["sources"]:
            return {"summary": summary[0] if summary else None, "artists": [],
                    "gaps": relate.query(queries.CLEARANCE_GAPS, {"id": rid}, database=database),
                    "songs": []}
        credits = relate.query(queries.CLEARANCE_ARTISTS, {"id": rid, "limit": limit},
                               database=database)
        gaps = relate.query(queries.CLEARANCE_GAPS, {"id": rid}, database=database)
        songs = relate.query(queries.CLEARANCE_SONGS, {"id": rid, "limit": limit},
                             database=database) if gaps[0]["songs"] else []
        return {"summary": summary[0], "artists": credits, "gaps": gaps, "songs": songs}
    if name == "bridge":
        return {"path": relate.query(queries.BRIDGE, {"a": _need(args, "a"), "b": _need(args, "b")},
                                     database=database)}
    if name == "lineage":
        rid = _need(args, "recording_id")
        limit = _bounded(args, "limit", 20, 200)
        direction = args.get("direction", "upstream")
        if direction not in ("upstream", "downstream"):
            raise ValueError("direction must be upstream or downstream")
        cypher = queries.ANCESTORS if direction == "upstream" else queries.DESCENDANTS
        return {"direction": direction,
                "nodes": relate.query(cypher, {"id": rid, "limit": limit}, database=database)}
    if name == "roots":
        return {"roots": relate.query(queries.ROOTS,
                                      {"id": _need(args, "recording_id"),
                                       "limit": _bounded(args, "limit", 10, 50)},
                                      database=database)}
    if name == "works":
        rows, mode = search.work_search(_need(args, "query"), _bounded(args, "limit", 5, 20),
                                        database)
        return {"mode": mode, "count": len(rows), "works": rows}
    if name == "versions":
        return {"versions": search.work_versions(_need(args, "work_id"),
                                                 _bounded(args, "limit", 20, 100), database)}
    if name == "stats":
        return {"nodes": relate.query(queries.STATS, database=database),
                "relationships": relate.query(queries.REL_STATS, database=database)}
    raise ValueError(f"unknown tool: {name}")


def _answer(message_id, result=None, error=None):
    if error is not None:
        return {"jsonrpc": "2.0", "id": message_id,
                "error": {"code": -32603, "message": str(error)}}
    return {"jsonrpc": "2.0", "id": message_id, "result": result}


def handle(message, database=None):
    """One JSON-RPC message -> response dict, or None for a notification."""
    method = message.get("method")
    message_id = message.get("id")
    params = message.get("params") or {}
    if message_id is None:  # notification (e.g. notifications/initialized)
        return None
    if method == "initialize":
        return _answer(message_id, {
            "protocolVersion": params.get("protocolVersion") or PROTOCOL,
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": SERVER})
    if method == "ping":
        return _answer(message_id, {})
    if method == "tools/list":
        return _answer(message_id, {"tools": TOOLS})
    if method == "tools/call":
        name = params.get("name")
        arguments = params.get("arguments") or {}
        try:
            payload = call_tool(name, arguments, database)
            return _answer(message_id, {
                "content": [{"type": "text", "text": json.dumps(payload, default=str)}],
                "isError": False})
        except Exception as exc:  # noqa: BLE001 - a tool error must reach the agent, not crash
            return _answer(message_id, {
                "content": [{"type": "text", "text": f"{type(exc).__name__}: {exc}"}],
                "isError": True})
    return _answer(message_id, error=f"method not found: {method}")


def serve(database, stdin=None, stdout=None):
    stdin = stdin or sys.stdin
    stdout = stdout or sys.stdout
    relate.open_http(database)
    try:
        for line in stdin:
            line = line.strip()
            if not line:
                continue
            try:
                message = json.loads(line)
            except ValueError:
                stdout.write(json.dumps(_answer(None, error="parse error: not JSON")) + "\n")
                stdout.flush()
                continue
            response = handle(message, database)
            if response is not None:
                stdout.write(json.dumps(response, default=str) + "\n")
                stdout.flush()
    finally:
        relate.close_http()


def main(argv=None):
    ap = argparse.ArgumentParser(description="Rootline MCP server (stdio, read-only)")
    ap.add_argument("--db", default=str(relate.DEFAULT_DB))
    args = ap.parse_args(argv)
    db = Path(args.db)
    if not db.exists():
        raise SystemExit(f"Store not found: {db}\nRun: python -m rootline.build")
    try:
        serve(db)
    except relate.RelateError as exc:
        raise SystemExit(f"error: {exc}")
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
