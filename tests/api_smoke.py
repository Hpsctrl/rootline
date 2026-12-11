"""Prove the web app's native HTTP Query API backend is correct and faster.

    python tests/api_smoke.py [--db store/rootline.rl]

Opens one `relate serve --http` process over the store (the backend
`python server.py` now uses), checks that it does not lock the store for
writers, that every statement returns the same rows as the one-shot CLI path,
drives the shipped web API through it, and measures the per-request wall time
both ways. Exit code 1 on any mismatch or if the warm path is not at least 3x
faster.
"""
import argparse
import json
import statistics
import subprocess
import sys
import time
from pathlib import Path
from threading import Thread
from urllib.parse import urlencode
from urllib.request import ProxyHandler, build_opener

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import server  # noqa: E402
from rootline import queries, relate, search  # noqa: E402

DEMO = "bccaafb3-83a7-406e-aaf7-a03408122e3c"   # Blow My Speakers Up
THINK = "627d6732-e616-41d8-86cd-69d97c2c4d1d"  # Think (About It)
AMEN = "61ef31c0-d65b-4d76-b9bb-80eec6e107de"   # Amen, Brother
MIN_SPEEDUP = 3.0


def norm(rows):
    """Comparable form of rows: JSON-normalized, floats rounded to 6 dp."""
    def clean(value):
        if isinstance(value, float):
            return round(value, 6)
        if isinstance(value, dict):
            return {k: clean(v) for k, v in value.items()}
        if isinstance(value, (list, tuple)):
            return [clean(v) for v in value]
        return value
    return json.dumps([clean(r) for r in rows], sort_keys=True, default=str)


def battery():
    hybrid = search.hybrid_params("the pay back", 5)
    work = search.hybrid_params("pay back", 3)
    return [
        ("song by id", queries.SONG, {"id": AMEN}),
        ("clearance gaps", queries.CLEARANCE_GAPS, {"id": DEMO}),
        ("shortest bridge", queries.BRIDGE, {"a": THINK, "b": AMEN}),
        ("ancestor paths", queries.ANCESTOR_PATHS, {"id": DEMO, "limit": 20}),
        ("hybrid search", queries.HYBRID_SEARCH, hybrid),
        ("work hybrid search", queries.WORK_HYBRID, work),
    ]


def median_ms(fn, runs):
    times = []
    for _ in range(runs):
        started = time.perf_counter()
        result = fn()
        times.append((time.perf_counter() - started) * 1000.0)
    return statistics.median(times), result


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=str(relate.DEFAULT_DB))
    ap.add_argument("--runs", type=int, default=3)
    args = ap.parse_args()
    db = Path(args.db)
    if not db.exists():
        print(f"FAIL: store not found: {db}")
        return 1

    backend = relate.open_http(db)
    failed = 0
    try:
        assert relate.http_backend() is backend, "open_http did not install the backend"
        print(f"  PASS  native HTTP Query API backend open on {backend.base}")

        # 0. The server must not lock the store file: a judge keeps the web app
        #    open in one terminal and still runs the what-if (or verify.ps1) in
        #    another. A plain (writable) open is the exact thing that failed
        #    with exit 5, storage locked, when the server served the file.
        writer = subprocess.run(
            [relate.relate_bin(), "query", "MATCH (n) RETURN count(n) AS n",
             "--database", str(db), "--mode", "jsonl"],
            capture_output=True, text=True, encoding="utf-8", errors="replace")
        if writer.returncode == 0:
            print("  PASS  a writable open still works while the web backend runs (store not locked)")
        else:
            failed += 1
            print(f"  FAIL  the web backend locks the store: exit {writer.returncode} "
                  f"{(writer.stderr or writer.stdout or '').strip()[:200]}")

        # 1. Row-for-row parity with the one-shot CLI path, same store.
        timings = []
        for label, cypher, params in battery():
            cold_ms, cold_rows = median_ms(
                lambda c=cypher, p=params: relate.query_cli(c, params=p, database=db), args.runs)
            warm_ms, envelope = median_ms(
                lambda c=cypher, p=params: relate.query_envelope(c, params=p, database=db), args.runs)
            if norm(envelope["rows"]) == norm(cold_rows):
                print(f"  PASS  {label}: HTTP rows match the CLI")
            else:
                failed += 1
                print(f"  FAIL  {label}: HTTP rows differ from the CLI")
            timings.append((label, cold_ms, warm_ms, envelope.get("timings", {}).get("execute_ms")))

        # 2. The shipped web API answers through the same warm backend.
        server.DB = db
        opener = build_opener(ProxyHandler({}))
        with server.ThreadingHTTPServer(("127.0.0.1", 0), server.Handler) as httpd:
            worker = Thread(target=httpd.serve_forever, daemon=True)
            worker.start()
            base = f"http://127.0.0.1:{httpd.server_port}"

            def api(path, **params):
                url = f"{base}/api/{path}"
                if params:
                    url += "?" + urlencode(params)
                with opener.open(url, timeout=30) as response:
                    return json.loads(response.read().decode("utf-8"))

            try:
                report = api("clearance", id=DEMO)
                if report["summary"] == {"sources": 39, "artists": 8, "credited": 9}:
                    print("  PASS  /api/clearance over HTTP: 39 sources, 8 artists, 9 credited")
                else:
                    failed += 1
                    print(f"  FAIL  /api/clearance over HTTP: {report['summary']}")
                hits = api("search", q="amen brother")
                if any(r["title"] == "Amen, Brother" for r in hits):
                    print("  PASS  /api/search over HTTP finds Amen, Brother")
                else:
                    failed += 1
                    print(f"  FAIL  /api/search over HTTP: {hits[:3]}")
            finally:
                httpd.shutdown()
                worker.join()

        # 3. Latency: the warm path must beat the per-request CLI clearly.
        print("  query                          CLI ms   HTTP ms   engine ms")
        for label, cold_ms, warm_ms, engine_ms in timings:
            engine = f"{engine_ms:8.2f}" if engine_ms is not None else "       -"
            print(f"  {label:28} {cold_ms:8.1f} {warm_ms:8.2f} {engine}")
        cold_all = statistics.median(t[1] for t in timings)
        warm_all = statistics.median(t[2] for t in timings)
        speedup = cold_all / warm_all if warm_all else 0.0
        if speedup >= MIN_SPEEDUP:
            print(f"  PASS  warm HTTP is {speedup:.1f}x faster per request "
                  f"({cold_all:.1f} ms -> {warm_all:.2f} ms median)")
        else:
            failed += 1
            print(f"  FAIL  warm HTTP only {speedup:.1f}x faster "
                  f"({cold_all:.1f} ms -> {warm_all:.2f} ms), expected {MIN_SPEEDUP:.0f}x+")
    finally:
        relate.close_http()

    # 4. Closing the backend falls back to the CLI, still answering.
    if relate.http_backend() is None:
        print("  PASS  close_http restores the one-shot CLI path")
    else:
        failed += 1
        print("  FAIL  close_http left a backend installed")
    if relate.query(queries.SONG, {"id": AMEN}, database=db)[0]["title"] == "Amen, Brother":
        print("  PASS  CLI fallback still answers after close")
    else:
        failed += 1
        print("  FAIL  CLI fallback did not answer after close")

    if failed:
        print(f"API SMOKE FAILED: {failed} check(s)")
        return 1
    print("API SMOKE PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
