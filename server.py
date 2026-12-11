"""Rootline web app: a tiny local server over the Relate store.

    python server.py            # http://127.0.0.1:8765
"""
import argparse
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from rootline import queries, relate, search

ROOT = Path(__file__).resolve().parent
WEB = ROOT / "web"
DB = relate.DEFAULT_DB


def rows(query, params=None):
    return relate.query(query, params=params, database=DB)


def api(path, qs):
    if path == "/api/search":
        if qs.get("hybrid") == "1":
            hits, _mode = search.hybrid(qs.get("q", ""), 25, DB)
        else:
            hits, _mode = search.search(qs.get("q", ""), 25, DB)
        return hits
    if path == "/api/songs":
        hits, _mode = search.work_search(qs.get("q", ""), 8, DB)
        return hits
    if path == "/api/versions":
        return search.work_versions(qs["id"], 100, DB)
    if path == "/api/connected":
        hits, _mode = search.hybrid_connected(qs.get("q", ""), 5, DB)
        return hits
    if path == "/api/song":
        return rows(queries.SONG, {"id": qs["id"]})
    if path == "/api/roots":
        return rows(queries.ROOTS, {"id": qs["id"], "limit": 12})
    if path == "/api/ancestors":
        return rows(queries.ANCESTOR_PATHS, {"id": qs["id"], "limit": 200})
    if path == "/api/descendants":
        return rows(queries.DESCENDANT_PATHS, {"id": qs["id"], "limit": 200})
    if path == "/api/upstream":
        return rows(queries.ANCESTORS, {"id": qs["id"], "limit": 50})
    if path == "/api/downstream":
        return rows(queries.DESCENDANTS, {"id": qs["id"], "limit": 50})
    if path == "/api/covers":
        return rows(queries.COVERS, {"id": qs["id"], "limit": 50})
    if path == "/api/clearance":
        rid = qs["id"]
        summary = rows(queries.CLEARANCE, {"id": rid})
        if not summary:
            return {"summary": None, "credits": [], "gaps": None, "songs": []}
        credits = rows(queries.CLEARANCE_ARTISTS, {"id": rid, "limit": 100}) if summary[0]["artists"] else []
        gaps = rows(queries.CLEARANCE_GAPS, {"id": rid})[0]
        songs = rows(queries.CLEARANCE_SONGS, {"id": rid, "limit": 100}) if gaps["songs"] else []
        return {"summary": summary[0], "credits": credits, "gaps": gaps, "songs": songs}
    if path == "/api/bridge":
        return rows(queries.BRIDGE, {"a": qs["a"], "b": qs["b"]})
    if path == "/api/top":
        return rows(queries.MOST_SAMPLED, {"limit": 10})
    if path == "/api/influential":
        return rows(queries.MOST_INFLUENTIAL, {"limit": 8})
    if path == "/api/stats":
        return {"nodes": rows(queries.STATS), "relationships": rows(queries.REL_STATS)}
    raise KeyError(path)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def send_json(self, payload, status=200):
        body = json.dumps(payload, default=str).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        parsed = urlparse(self.path)
        try:
            if parsed.path.startswith("/api/"):
                qs = {k: v[0] for k, v in parse_qs(parsed.query).items()}
                self.send_json(api(parsed.path, qs))
                return
            target = WEB / ("index.html" if parsed.path in ("/", "") else parsed.path.lstrip("/"))
            if not target.is_file() or WEB not in target.resolve().parents:
                self.send_error(404)
                return
            body = target.read_bytes()
            ctype = {"html": "text/html; charset=utf-8", "js": "text/javascript",
                     "css": "text/css", "svg": "image/svg+xml"}.get(target.suffix.lstrip("."), "application/octet-stream")
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        except KeyError as e:
            self.send_json({"error": f"unknown endpoint or missing parameter: {e}"}, 400)
        except relate.RelateError as e:
            self.send_json({"error": str(e)}, 500)


def main():
    global DB
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--db", default=str(relate.DEFAULT_DB))
    ap.add_argument("--backend", choices=("http", "cli"), default="http",
                    help="http: one warm native Relate HTTP Query API server (default); "
                         "cli: one 'relate query' process per request")
    args = ap.parse_args()
    DB = Path(args.db)
    if not DB.exists():
        raise SystemExit(f"Store not found: {DB}\nRun: python -m rootline.build")
    try:
        httpd = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    except (OSError, OverflowError) as exc:
        raise SystemExit(
            f"Cannot listen on 127.0.0.1:{args.port}: {exc}\n"
            "Another process may be using the port; try: python server.py --port 8766")
    backend = None
    if args.backend == "http":
        try:
            backend = relate.open_http(DB)
        except relate.RelateError as exc:
            print(f"warning: native HTTP backend unavailable ({exc}); using the CLI backend", flush=True)
    # args.port may be 0 (let the OS choose) - print the real bound port.
    # flush=True so a script or test can read the port from a pipe.
    print(f"Rootline on http://127.0.0.1:{httpd.server_port}  (store: {DB})", flush=True)
    if backend is not None:
        print(f"Relate HTTP Query API (native, one open store) on {backend.base}", flush=True)
    try:
        httpd.serve_forever()
    finally:
        relate.close_http()


if __name__ == "__main__":
    main()
