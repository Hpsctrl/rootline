"""Thin wrapper around the Relate CLI and Relate's native HTTP Query API.

The CLI is the single source of truth for the store. For a long-lived process
(the web app) spawning one CLI process per request would pay a full process
start and store open every time, so this module can instead hold one native
`relate serve --http` process open and send statements to it (Neo4j Query API
v2 shape). `open_http()` switches the process over; `query()` then uses it,
while `query_cli()` always measures the old one-shot path.
"""
import json
import os
import shutil
import socket
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DB = ROOT / "store" / "rootline.rl"


class RelateError(RuntimeError):
    def __init__(self, message, code=None, details=None):
        super().__init__(message)
        self.code = code
        self.details = details


def relate_bin():
    exe = shutil.which("relate")
    if not exe:
        raise RelateError("The 'relate' CLI is not on PATH. Install it from https://relatedb.ai")
    return exe


def _cmd(cypher, params, database, mode, timeout, read_only=False):
    cmd = [relate_bin(), "query", cypher, "--database", str(database or DEFAULT_DB), "--mode", mode]
    if read_only:
        cmd.append("--read-only")
    for key, value in (params or {}).items():
        # Values are JSON-parsed by the CLI; serialize so a title like "true"
        # stays the string "true" and an id never turns into a number.
        cmd += ["--param", f"{key}={json.dumps(value)}"]
    if timeout:
        cmd += ["--timeout", timeout]
    return cmd


def _free_port():
    sock = socket.socket()
    try:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]
    finally:
        sock.close()


def _kill_on_close_job(proc):
    """Put a child in a Windows Job Object that kills it when this process dies.

    A hard-killed app (or a test that calls proc.terminate()) would otherwise
    orphan `relate serve`, and an orphan keeps the store locked for writers
    (measured: a write from another process fails with exit 5, storage locked).
    Returns the job handle to close later, or None where unsupported.
    """
    if os.name != "nt":
        return None
    import ctypes
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateJobObjectW.restype = wintypes.HANDLE
    kernel32.CreateJobObjectW.argtypes = [wintypes.LPVOID, wintypes.LPCWSTR]
    kernel32.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, wintypes.LPVOID, wintypes.DWORD]
    kernel32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    job = kernel32.CreateJobObjectW(None, None)
    if not job:
        return None

    class BasicLimits(ctypes.Structure):
        _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64),
                    ("PerJobUserTimeLimit", ctypes.c_int64),
                    ("LimitFlags", wintypes.DWORD),
                    ("MinimumWorkingSetSize", ctypes.c_size_t),
                    ("MaximumWorkingSetSize", ctypes.c_size_t),
                    ("ActiveProcessLimit", wintypes.DWORD),
                    ("Affinity", ctypes.c_size_t),
                    ("PriorityClass", wintypes.DWORD),
                    ("SchedulingClass", wintypes.DWORD)]

    class IoCounters(ctypes.Structure):
        _fields_ = [("ReadOperationCount", ctypes.c_uint64),
                    ("WriteOperationCount", ctypes.c_uint64),
                    ("OtherOperationCount", ctypes.c_uint64),
                    ("ReadTransferCount", ctypes.c_uint64),
                    ("WriteTransferCount", ctypes.c_uint64),
                    ("OtherTransferCount", ctypes.c_uint64)]

    class ExtendedLimits(ctypes.Structure):
        _fields_ = [("BasicLimitInformation", BasicLimits),
                    ("IoInfo", IoCounters),
                    ("ProcessMemoryLimit", ctypes.c_size_t),
                    ("JobMemoryLimit", ctypes.c_size_t),
                    ("PeakProcessMemoryUsed", ctypes.c_size_t),
                    ("PeakJobMemoryUsed", ctypes.c_size_t)]

    limits = ExtendedLimits()
    limits.BasicLimitInformation.LimitFlags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    ok = kernel32.SetInformationJobObject(
        job, 9, ctypes.byref(limits), ctypes.sizeof(limits))  # JobObjectExtendedLimitInformation
    if ok:
        ok = kernel32.AssignProcessToJobObject(job, wintypes.HANDLE(int(proc._handle)))
    if not ok:
        kernel32.CloseHandle(job)
        return None
    return job


class HttpBackend:
    """One native Relate HTTP Query API server over a read-only in-memory copy.

    `relate serve --database :memory: --load <store> --http <port> --auth none`
    reads the committed store once, releases the file, and serves the graph
    from memory. Serving the file directly with `--read-only` also works, but
    on a `.rl` store it keeps the file locked: measured, a second process's
    writable open then fails with exit 5, `storage locked`, so a judge could
    not run the what-if (or verify.ps1) while the web app was open. The loaded
    form frees the file for writers; the server's view is the store as of
    startup, which is all a read-only app needs. On loopback only, so no
    credential is checked (`--auth none`) and nothing is exposed.
    """

    def __init__(self, database):
        self.database = Path(database).resolve()
        if not self.database.exists():
            raise RelateError(f"Store not found: {self.database} (build it with: python -m rootline.build)")
        self.port = _free_port()
        self.base = f"http://127.0.0.1:{self.port}"
        self.proc = subprocess.Popen(
            [relate_bin(), "serve", "--database", ":memory:", "--load", str(self.database),
             "--http", str(self.port), "--auth", "none"],
            stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
            text=True, encoding="utf-8", errors="replace")
        self.job = _kill_on_close_job(self.proc)
        try:
            self._wait_ready()
        except Exception:
            self.close()
            raise

    def _stderr_tail(self, limit=800):
        try:
            if self.proc.stderr and self.proc.poll() is not None:
                return (self.proc.stderr.read() or "").strip()[-limit:]
        except Exception:  # noqa: BLE001 - diagnostics must never mask the real error
            pass
        return ""

    def _wait_ready(self, timeout=30.0):
        deadline = time.time() + timeout
        while time.time() < deadline:
            if self.proc.poll() is not None:
                raise RelateError(
                    f"relate serve exited during startup (exit {self.proc.returncode}): "
                    f"{self._stderr_tail() or 'no stderr'}")
            try:
                with urllib.request.urlopen(self.base + "/", timeout=1) as resp:
                    json.loads(resp.read().decode("utf-8"))
                return
            except Exception:  # noqa: BLE001 - not listening yet
                time.sleep(0.05)
        raise RelateError(f"relate serve did not answer on {self.base} within {timeout:.0f}s")

    def query_envelope(self, cypher, params=None, timeout=120):
        """POST one statement and return rows, columns, timings and any plan."""
        body = json.dumps({"statement": cypher, "parameters": params or {}}).encode("utf-8")
        request = urllib.request.Request(
            self.base + "/db/neo4j/query/v2", data=body,
            headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(request, timeout=timeout) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            try:
                errors = json.loads(exc.read().decode("utf-8")).get("errors") or []
            except Exception:  # noqa: BLE001
                errors = []
            message = "; ".join(e.get("message", "") for e in errors) or f"HTTP {exc.code}"
            raise RelateError(message, code=exc.code) from None
        except urllib.error.URLError as exc:
            raise RelateError(f"HTTP Query API unreachable: {exc.reason}") from None
        data = payload.get("data") or {}
        fields = data.get("fields") or []
        rows = [dict(zip(fields, values)) for values in data.get("values") or []]
        envelope = {"rows": rows, "columns": fields, "timings": payload.get("timings") or {}}
        # The CLI envelope names a PROFILE/EXPLAIN plan "plan"; the HTTP answer
        # carries it as profiledQueryPlan (PROFILE) or queryPlan (EXPLAIN).
        plan = payload.get("profiledQueryPlan") or payload.get("queryPlan")
        if plan is not None:
            envelope["plan"] = plan
        return envelope

    def close(self):
        if self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait()
        if self.proc.stderr:
            try:
                self.proc.stderr.close()
            except Exception:  # noqa: BLE001
                pass
        if getattr(self, "job", None):
            import ctypes
            from ctypes import wintypes
            kernel32 = ctypes.WinDLL("kernel32")
            kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
            kernel32.CloseHandle(self.job)
            self.job = None


_http = None


def http_backend():
    """The warm native backend for this process, or None."""
    return _http


def open_http(database=None, attempts=3):
    """Open one native HTTP Query API server over `database` and route
    `query()`/`query_envelope()` through it. Falls back to nothing (raises)
    if serve cannot start; callers may catch and keep the CLI path."""
    global _http
    close_http()
    last = None
    for _ in range(attempts):
        try:
            _http = HttpBackend(database or DEFAULT_DB)
            return _http
        except RelateError as exc:
            last = exc
    raise last


def close_http():
    global _http
    if _http is not None:
        _http.close()
        _http = None


def _same_store(database):
    if _http is None:
        return False
    return Path(database or DEFAULT_DB).resolve() == _http.database


def query_envelope_cli(cypher, params=None, database=None, timeout=None):
    """Run one statement through the one-shot CLI (the pre-HTTP path)."""
    db = str(database or DEFAULT_DB)
    if db != ":memory:" and not Path(db).exists():
        raise RelateError(f"Store not found: {db} (build it with: python -m rootline.build)")
    proc = subprocess.run(_cmd(cypher, params, db, "envelope", timeout, read_only=True),
                          capture_output=True, text=True, encoding="utf-8", errors="replace")
    if proc.returncode != 0:
        raise RelateError(proc.stderr.strip() or proc.stdout.strip(), code=proc.returncode)
    out = proc.stdout.strip()
    return json.loads(out) if out else {"rows": [], "columns": [], "timings": {}}


def query_envelope(cypher, params=None, database=None, timeout=None):
    """Run one statement and return the full envelope: rows, columns and timings.

    Uses the warm native HTTP backend when one is open for this store,
    otherwise the one-shot CLI.
    """
    if _same_store(database):
        return _http.query_envelope(cypher, params)
    return query_envelope_cli(cypher, params, database, timeout)


def query(cypher, params=None, database=None, timeout=None):
    """Run one Cypher statement and return its rows."""
    return query_envelope(cypher, params, database, timeout).get("rows", [])


def query_cli(cypher, params=None, database=None, timeout=None):
    """Run one statement through the CLI even when a warm backend is open."""
    return query_envelope_cli(cypher, params, database, timeout).get("rows", [])


def run_script(text, database=None, params=None):
    """Execute a multi-statement Cypher script through stdin (dot-commands allowed)."""
    cmd = [relate_bin(), "query", "--database", str(database or DEFAULT_DB), "--mode", "jsonl"]
    for key, value in (params or {}).items():
        cmd += ["--param", f"{key}={json.dumps(value)}"]
    proc = subprocess.run(cmd, input=text, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if proc.returncode != 0:
        raise RelateError(proc.stderr.strip() or proc.stdout.strip(), code=proc.returncode)
    return proc.stdout
