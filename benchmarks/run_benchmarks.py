"""Rootline benchmark suite: one command, zero API keys, no network.

    python benchmarks/run_benchmarks.py            # full: graph baselines + 1x/5x/10x scale + warm
    python benchmarks/run_benchmarks.py --quick    # 1x/5x, fewer repeats
    python benchmarks/run_benchmarks.py --suite graph
    python benchmarks/run_benchmarks.py --suite scale
    python benchmarks/run_benchmarks.py --suite warm
    python benchmarks/run_benchmarks.py --suite app

Every table is measured from real Relate stores and real SQLite/Python
baselines on this machine. Results are printed as Markdown and saved to
benchmarks/results/latest.json.
"""
import argparse
import json
import platform
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from benchmarks import app, common, graph_vs_flat, scale, warm  # noqa: E402
from rootline import relate  # noqa: E402


def environment():
    try:
        version = subprocess.run([relate.relate_bin(), "--version"], capture_output=True,
                                 text=True, encoding="utf-8", errors="replace").stdout.strip()
    except Exception as exc:  # noqa: BLE001
        version = f"unavailable: {exc}"
    return {
        "date": time.strftime("%Y-%m-%d %H:%M:%S"),
        "python": platform.python_version(),
        "platform": platform.platform(),
        "relate": version.splitlines()[0] if version else "unknown",
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--quick", action="store_true", help="smaller scale set and fewer repeats")
    ap.add_argument("--suite", choices=("all", "graph", "scale", "warm", "app"), default="all")
    args = ap.parse_args()

    env = environment()
    print("# Rootline benchmark run\n")
    for key, value in env.items():
        print(f"- {key}: {value}")
    print()

    result = {"environment": env}
    ok = True

    if args.suite in ("all", "graph"):
        graph = graph_vs_flat.run(repeats=5)
        graph_vs_flat.report(graph)
        result["graph_vs_flat"] = graph
        ok = ok and all(q["agree"] for q in graph["questions"])

    if args.suite in ("all", "scale"):
        scales = (1, 5) if args.quick else (1, 5, 10)
        scaled = scale.run(scales=scales, repeats=5 if args.quick else 7)
        scale.report(scaled)
        result["scale"] = scaled
        ok = (ok and all(q["correct"] for r in scaled for q in r["queries"])
              and all(r["memory"]["graph_fits"] for r in scaled))

    if args.suite in ("all", "warm"):
        warmed = warm.run(repeats=3 if args.quick else 5,
                          per_worker=10 if args.quick else 30)
        warm.report(warmed)
        result["warm_vs_cold"] = warmed
        ok = ok and warm.ok(warmed)

    if args.suite in ("all", "app"):
        app_result = app.run(quick=args.quick)
        app.report(app_result)
        result["app"] = app_result
        ok = ok and app.ok(app_result)

    common.RESULTS.mkdir(parents=True, exist_ok=True)
    out = common.RESULTS / "latest.json"
    out.write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(f"saved: {out}")
    print("\nBENCHMARKS PASSED" if ok else "\nBENCHMARKS FAILED", file=sys.stderr if not ok else sys.stdout)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
