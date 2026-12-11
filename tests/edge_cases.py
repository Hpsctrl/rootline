"""Judge-friction edge cases for the Rootline CLI and query layer.

    python tests/edge_cases.py [--db store/rootline.rl]

The happy-path checks live in verify.ps1 / verify.py. This file is the
adversarial pass: unusual input, a missing store, a what-if that would cut
nothing, a store path containing a space, and an injection-shaped search
string. Every case must fail (or succeed) with a clear message and a sane
exit code - never a Python traceback - and the graph must be unchanged at
the end.
"""
import argparse
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from rootline import relate  # noqa: E402

AMEN = "61ef31c0-d65b-4d76-b9bb-80eec6e107de"   # Amen, Brother
THINK = "627d6732-e616-41d8-86cd-69d97c2c4d1d"  # Think (About It)

failures = 0


def check(name, ok, detail=""):
    global failures
    if ok:
        print(f"PASS  {name}")
    else:
        failures += 1
        print(f"FAIL  {name}  ({detail})")


def run(db, *args):
    return subprocess.run(
        [sys.executable, "-m", "rootline.cli", "--db", str(db), *args],
        cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8", errors="replace")


def text(proc):
    return (proc.stdout or "") + (proc.stderr or "")


def clean(proc):
    return "Traceback" not in text(proc)


def main():
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=str(relate.DEFAULT_DB))
    db = Path(ap.parse_args().db)
    if not db.exists():
        print(f"FAIL  store exists: {db} not found")
        return 1

    # 1. A recording bridged to itself is 0 hops, not the shortest cycle.
    p = run(db, "bridge", AMEN, AMEN)
    check("bridge to itself is 0 hops, not a cycle",
          p.returncode == 0 and "0 hop(s)" in p.stdout, text(p))

    # 2. An empty search and a punctuation-only search are empty, not errors.
    for q in ("", "!!! ..."):
        p = run(db, "search", q)
        check(f"search {q!r} exits 0 with Nothing found",
              p.returncode == 0 and "Nothing found." in p.stdout and clean(p), text(p))

    # 3. --limit 0 is a valid empty result; a negative limit is a usage error.
    p = run(db, "search", "amen brother", "--limit", "0")
    check("--limit 0 returns an empty result",
          p.returncode == 0 and "Nothing found." in p.stdout and clean(p), text(p))
    p = run(db, "search", "amen", "--limit", "-1")
    check("negative --limit is a usage error, not a traceback",
          p.returncode == 2 and "must be 0 or greater" in text(p) and clean(p), text(p))
    p = run(db, "search", "amen", "--limit", str(2**63))
    check("oversized --limit is a usage error, not an engine error",
          p.returncode == 2 and "64-bit" in text(p) and clean(p), text(p))

    # 4. A missing store is one clean error line with the runtime exit code.
    missing = Path(tempfile.gettempdir()) / "rootline-no-such-store.rl"
    p = run(missing, "stats")
    check("missing store prints one clean error (exit 1)",
          p.returncode == 1 and "Store not found" in p.stderr and clean(p), text(p))

    # 5. What-if preflight: no such credit, and no such anchor. Both must
    #    refuse (exit 2) and leave the graph untouched.
    p = run(db, "whatif", "--from", "no-such-id", "--to", AMEN, "--anchor", AMEN)
    check("what-if on a missing credit refuses (exit 2)",
          p.returncode == 2 and "no SAMPLES credit" in p.stderr and clean(p), text(p))

    edge = relate.query(
        "MATCH (a:Recording)-[:SAMPLES]->(b:Recording) "
        "RETURN a.id AS a, b.id AS b LIMIT 1", database=str(db))[0]
    p = run(db, "whatif", "--from", edge["a"], "--to", edge["b"], "--anchor", "no-such-id")
    check("what-if with a missing anchor refuses (exit 2)",
          p.returncode == 2 and "anchor recording not found" in p.stderr and clean(p), text(p))
    kept = relate.query(
        f"MATCH (:Recording {{id:'{edge['a']}'}})-[:SAMPLES]->(:Recording {{id:'{edge['b']}'}}) "
        "RETURN count(*) AS n", database=str(db))[0]["n"]
    check("refused what-if leaves the credit in place", kept == 1, kept)

    # 6. Unknown ids are friendly, not crashes, for every lookup command.
    for cmd, message in (
            ("song", "No such recording"),
            ("clearance", "No such recording"),
            ("roots", "No upstream samples"),
            ("family", "No covers"),
            ("ancestors", "No upstream sources"),
            ("descendants", "No descendants"),
            ("bridge", "No sample path")):
        args = (cmd, "no-such-id") if cmd != "bridge" else (cmd, "no-such-id", "other-missing")
        p = run(db, *args)
        check(f"{cmd} on unknown ids exits 0 with a message",
              p.returncode == 0 and message in text(p) and clean(p), text(p))

    # 7. Injection-shaped input is just text: parameters, never concatenation.
    p = run(db, "search", "x'); MATCH (n) DETACH DELETE n; //")
    nodes = relate.query("MATCH (n) RETURN count(n) AS n", database=str(db))[0]["n"]
    check("search input cannot change the graph",
          p.returncode == 0 and clean(p) and nodes > 10000, f"{text(p)} nodes={nodes}")

    # 8. Unicode survives the CLI round trip.
    p = run(db, "search", "Beyoncé")
    check("unicode search round-trips", p.returncode == 0 and "Beyoncé" in p.stdout and clean(p),
          text(p))

    # 9. Windows path handling: the same store under a directory with a space.
    with tempfile.TemporaryDirectory() as td:
        spaced = Path(td) / "store with space"
        spaced.mkdir()
        target = spaced / "rootline.rl"
        shutil.copyfile(db, target)
        p = run(target, "bridge", AMEN, AMEN)
        check("store path containing a space works",
              p.returncode == 0 and "0 hop(s)" in p.stdout and clean(p), text(p))

        # Store locations a judge actually hits: a unicode name (accent and
        # emoji), a path over the old Windows 260-character limit, and a
        # read-only file (a zip extract or a shared drive).
        uni = Path(td) / "m\u00fcsic \U0001f600 store"
        uni.mkdir()
        uni_store = uni / "rootline.rl"
        shutil.copyfile(db, uni_store)
        p = run(uni_store, "bridge", AMEN, AMEN)
        check("unicode store path works",
              p.returncode == 0 and "0 hop(s)" in p.stdout and clean(p), text(p))

        deep = Path(td)
        while len(str(deep)) < 300:
            deep = deep / ("segment_" + "x" * 30)
        deep.mkdir(parents=True)
        long_store = deep / "rootline.rl"
        shutil.copyfile(db, long_store)
        p = run(long_store, "stats")
        check(f"store path longer than 260 chars works ({len(str(long_store))} chars)",
              p.returncode == 0 and "Recording" in p.stdout and clean(p), text(p))

        ro = Path(td) / "readonly"
        ro.mkdir()
        ro_store = ro / "rootline.rl"
        shutil.copyfile(db, ro_store)
        os.chmod(ro_store, stat.S_IREAD)
        try:
            p = run(ro_store, "stats")
        finally:
            os.chmod(ro_store, stat.S_IWRITE | stat.S_IREAD)
        check("read-only store file is still readable",
              p.returncode == 0 and "Recording" in p.stdout and clean(p), text(p))

        # A directory passed as --db, and a truncated store: one clean error
        # line each, never a traceback.
        p = run(Path(td), "stats")
        check("directory as --db fails cleanly (exit 1)",
              p.returncode == 1 and clean(p), text(p))
        bad_store = Path(td) / "corrupt.rl"
        bad_store.write_bytes(db.read_bytes()[: db.stat().st_size // 2])
        p = run(bad_store, "stats")
        check("truncated store fails cleanly (exit 1)",
              p.returncode == 1 and clean(p), text(p))

    # 10. Rebuilding explains bad seeds and unwritable output instead of
    #     printing a Python traceback.
    with tempfile.TemporaryDirectory() as td:
        out = Path(td) / "out.rl"

        def build(*args):
            return subprocess.run(
                [sys.executable, "-m", "rootline.build", *args],
                cwd=str(ROOT), capture_output=True, text=True,
                encoding="utf-8", errors="replace")

        p = build("--seed", str(Path(td) / "no-such-seed.json"), "--out", str(out))
        check("build with a missing seed fails cleanly",
              p.returncode == 1 and "seed file not found" in text(p) and clean(p), text(p))

        corrupt = Path(td) / "corrupt-seed.json"
        corrupt.write_text("{not json", encoding="utf-8")
        p = build("--seed", str(corrupt), "--out", str(out))
        check("build with a corrupt seed fails cleanly",
              p.returncode == 1 and "not valid JSON" in text(p) and clean(p), text(p))

        wrong = Path(td) / "wrong-seed.json"
        wrong.write_text(json.dumps({"nodes": []}), encoding="utf-8")
        p = build("--seed", str(wrong), "--out", str(out))
        check("build with a seed missing 'edges' fails cleanly",
              p.returncode == 1 and "'nodes' and 'edges'" in text(p) and clean(p), text(p))

        blocker = Path(td) / "blocker"
        blocker.write_text("not a directory", encoding="utf-8")
        p = build("--seed", str(ROOT / "data" / "seed.json"), "--out", str(blocker / "out.rl"))
        check("build with an unwritable output fails cleanly",
              p.returncode == 1 and "cannot write store" in text(p) and clean(p), text(p))

    print()
    if failures:
        print(f"EDGE CASES FAILED: {failures} case(s)")
        return 1
    print("EDGE CASES PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
