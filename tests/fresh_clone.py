"""A fresh clone of the committed files still reaches a first result.

    python tests/fresh_clone.py

Copies the repository into a temporary directory whose path contains a space
(a real Windows install location), runs the shortest judge path there - one
ranked hybrid search - and regenerates the zero-install explorer from the
cloned store, asserting the result is byte-identical to the committed
`web/explorer.html`.

When git is available only `git ls-files` is copied, which is exactly what a
judge gets from `git clone`: an untracked helper file cannot mask a missing
commit. Without git the working tree is copied without caches. Exit 0 only
when every step passes.
"""
import hashlib
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
IGNORE = shutil.ignore_patterns(".git", "__pycache__", "*.pyc", ".verify",
                               ".venv", "node_modules", ".work")

failures = 0


def check(name, ok, detail=""):
    global failures
    if ok:
        print(f"PASS  {name}")
    else:
        failures += 1
        print(f"FAIL  {name}  ({detail})")


def tracked_files():
    """Tracked paths via git, or None when git or the repository is absent."""
    try:
        proc = subprocess.run(["git", "-C", str(ROOT), "ls-files", "-z"],
                              capture_output=True)
    except FileNotFoundError:
        return None
    if proc.returncode != 0:
        return None
    return [p for p in proc.stdout.decode("utf-8", "replace").split("\0") if p]


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run(clone, *args, timeout=180):
    return subprocess.run([sys.executable, *args], cwd=str(clone), capture_output=True,
                          text=True, encoding="utf-8", errors="replace", timeout=timeout)


def text(proc):
    return ((proc.stdout or "") + (proc.stderr or ""))[-800:]


def main():
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    temp = Path(tempfile.mkdtemp(prefix="rootline-clone-"))
    clone = temp / "Rootline Clone"  # a space in the path, like a real install
    try:
        tracked = tracked_files()
        if tracked is not None:
            for rel in tracked:
                src = ROOT / rel
                if not src.is_file():
                    continue
                dst = clone / rel
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, dst)
            mode = f"{len(tracked)} git-tracked files"
        else:
            shutil.copytree(ROOT, clone, ignore=IGNORE)
            mode = "working tree without caches (git unavailable)"
        print(f"fresh clone ({mode}) at {clone}")

        check("fresh clone contains the committed store",
              (clone / "store" / "rootline.rl").is_file())
        check("fresh clone contains the zero-install explorer",
              (clone / "web" / "explorer.html").is_file())
        check("fresh clone carries no build caches",
              not any(clone.rglob("__pycache__")) and not (clone / ".verify").exists())

        search = run(clone, "-m", "rootline.cli", "search", "the pay back", "--hybrid")
        check("one search reaches a first result in the fresh clone",
              search.returncode == 0 and "The Payback" in search.stdout, text(search))

        explorer = clone / "web" / "explorer.html"
        before, size = sha256(explorer), explorer.stat().st_size
        export = run(clone, "-m", "rootline.export_explorer")
        after = sha256(explorer) if explorer.is_file() else None
        check(f"the committed explorer regenerates byte-identically ({size:,} bytes)",
              export.returncode == 0 and before == after, text(export))
    finally:
        shutil.rmtree(temp, ignore_errors=True)

    print()
    if failures:
        print(f"FRESH CLONE FAILED: {failures} step(s)")
        return 1
    print("FRESH CLONE PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
