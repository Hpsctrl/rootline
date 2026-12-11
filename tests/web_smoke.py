"""Exercise the shipped HTML and read-only web API against the committed store.

    python tests/web_smoke.py
"""
import json
import sys
from pathlib import Path
from threading import Thread
from urllib.parse import urlencode
from urllib.request import ProxyHandler, build_opener

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from server import Handler, ThreadingHTTPServer  # noqa: E402


DEMO = "bccaafb3-83a7-406e-aaf7-a03408122e3c"
THINK = "627d6732-e616-41d8-86cd-69d97c2c4d1d"
AMEN = "61ef31c0-d65b-4d76-b9bb-80eec6e107de"


def main():
    opener = build_opener(ProxyHandler({}))
    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as httpd:
        worker = Thread(target=httpd.serve_forever, daemon=True)
        worker.start()
        base = f"http://127.0.0.1:{httpd.server_port}"

        def get(path, **params):
            url = f"{base}{path}?{urlencode(params)}" if params else f"{base}{path}"
            with opener.open(url, timeout=10) as response:
                return response.read().decode("utf-8")

        def api(path, **params):
            return json.loads(get(f"/api/{path}", **params))

        try:
            page = get("/", recording=DEMO, tab="clearance")
            assert "Try a clearance report" in page and f"recording={DEMO}" in page
            assert api("song", id=DEMO)[0]["title"] == "Blow My Speakers Up"

            report = api("clearance", id=DEMO)
            assert report["summary"] == {"sources": 39, "artists": 8, "credited": 9}, report
            assert len(report["credits"]) == 8, report
            james = report["credits"][0]
            assert james["artist"] == "James Brown" and james["sources"] == 2, james
            assert {r["title"] for r in james["recordings"]} == {"Funky Drummer", "The Payback"}, james
            for artist in report["credits"]:
                assert artist["sources"] == len({r["id"] for r in artist["recordings"]}), artist
            # The source links the browser renders lead back to real recordings.
            recording = james["recordings"][0]
            assert api("song", id=recording["id"])[0]["title"] == recording["title"]
            print("PASS  clearance link, coverage counts, and artist credit drill-down")

            # Composition side: one more hop from each source to its Work.
            assert report["gaps"] == {"with_song": 27, "songs": 27, "unknown": 12}, report["gaps"]
            assert len(report["songs"]) == 27, report["songs"]
            names = {s["song"] for s in report["songs"]}
            assert {"Funky Drummer", "The Payback", "Amen, Brother"} <= names, names
            payback = next(s for s in report["songs"] if s["song"] == "The Payback")
            assert payback["versions"] == 85, payback
            song_recording = payback["recordings"][0]
            assert api("song", id=song_recording["id"])[0]["title"] == song_recording["title"]
            print("PASS  composition side: 27 songs upstream, gaps 30 -> 12")

            assert api("clearance", id=THINK) == {
                "summary": {"sources": 0, "artists": 0, "credited": 0}, "credits": [],
                "gaps": {"with_song": 0, "songs": 0, "unknown": 0}, "songs": []}
            assert api("clearance", id="missing") == {"summary": None, "credits": [], "gaps": None, "songs": []}
            print("PASS  no upstream samples vs missing recording")

            bridge = api("bridge", a=THINK, b=AMEN)
            assert bridge and bridge[0]["hops"] == 2, bridge
            print("PASS  demo bridge")

            # Ranked full-text search: natural text without punctuation reaches
            # "Amen, Brother"; the old CONTAINS scan returns only "Amen Brother".
            hits = api("search", q="amen brother")
            assert any(r["title"] == "Amen, Brother" for r in hits), hits[:3]
            typo = api("search", q="amne brother")
            assert any(r["title"] == "Amen, Brother" for r in typo), typo[:3]
            print("PASS  ranked full-text search: punctuation-free and one-edit typo")
        finally:
            httpd.shutdown()
            worker.join()

    print("WEB SMOKE PASSED")


if __name__ == "__main__":
    main()
