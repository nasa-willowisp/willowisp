"""Stop-motion frames of individual tests, taken from NASA's science-camera image archives in PSI (prepared lazily).

For ACME experiments PSI holds, per test point, a zip of the data camera's frames converted to TIFF
(`..._Converted....zip`, 1-15 GB, 1360x1024 colour, one file per frame named with its timestamp:
`20210517_155831.966_ACME_21137A5_00172.tif`). The archive is never downloaded. On first request for a test:
  1. read only the zip's index over HTTP Range requests (~0.1 MB, a few seconds)
  2. pick N_FRAMES frames evenly spaced from ignition to flame-out. Ignition time and flame length come from the
     experiment table (ignition_gmt, flame_duration_s: flight event log and raw sensor data), and the frame
     names give each frame's time on the same flight clock
  3. fetch just those frames in parallel (~5 MB each), convert each to a small JPEG
  4. keep data/video/frames/<ACC>/<TESTID>/NN.jpg and meta.json (which frames, their times, the source archive)
A later request for the same test is served from disk. One test is prepared at a time, in a background thread.

    python -m rag.clips PSI-159 21137A5 21153A5      # prepare these now (pre-warm before a demo)

Needs ffmpeg (TIFF 16-bit -> JPEG); a static build in ~/.local/bin is enough.
"""
import io
import json
import re
import shutil
import struct
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
import zipfile
import zlib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import config

BASE = "https://psi.nasa.gov/geode-py/ws"
DIR = config.DATA / "video"
FRAMES = DIR / "frames"
UA = {"User-Agent": "psi-rag-downloader"}
N_FRAMES, LEAD_S, TAIL_S, WIDTH, WORKERS, MAX_QUEUE = 16, 0.5, 3, 640, 8, 6

_lock = threading.Lock()
_jobs: dict[tuple[str, str], str] = {}     # (acc, test) -> "queued" | "preparing" | "failed: ..."
_queue: list[tuple[str, str, str | None, float | None]] = []
_worker: threading.Thread | None = None


def _tool(name: str) -> str | None:
    return shutil.which(name) or next((str(p) for p in [Path.home() / ".local/bin" / name] if p.exists()), None)


def norm(test: str) -> str:
    return re.sub(r"[^A-Za-z0-9]", "", str(test)).upper()


class HttpFile(io.RawIOBase):
    """Seekable read-only file over HTTP Range requests, so zipfile can read the index of a remote archive."""

    def __init__(self, url: str):
        self.url, self.pos = url, 0
        with urllib.request.urlopen(urllib.request.Request(url, headers={**UA, "Range": "bytes=0-0"}), timeout=60) as r:
            self.size = int(r.headers["Content-Range"].split("/")[1])

    def seekable(self): return True
    def readable(self): return True
    def tell(self): return self.pos

    def seek(self, off, whence=0):
        self.pos = off if whence == 0 else self.pos + off if whence == 1 else self.size + off
        return self.pos

    def read(self, n=-1):
        n = self.size - self.pos if n < 0 else n
        if n <= 0 or self.pos >= self.size:
            return b""
        b = fetch_range(self.url, self.pos, min(self.size, self.pos + n) - 1)
        self.pos += len(b)
        return b

    def readinto(self, buf):
        b = self.read(len(buf))
        buf[:len(b)] = b
        return len(b)


def fetch_range(url: str, start: int, end: int) -> bytes:
    for attempt in range(3):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={**UA, "Range": f"bytes={start}-{end}"}), timeout=180) as r:
                return r.read()
        except Exception:  # noqa: BLE001
            if attempt == 2:
                raise
            time.sleep(2)


def presign(acc: str, name: str) -> str:
    q = urllib.parse.urlencode({"file": name, "version": 1, "redirect": "false"})
    with urllib.request.urlopen(urllib.request.Request(f"{BASE}/studies/{acc}/download?{q}", headers=UA), timeout=60) as r:
        url = r.read().decode().strip().strip('"')
    if not url.startswith("https://"):
        raise RuntimeError(f"PSI did not return a download link: {url[:120]}")
    return url


def archives(acc: str) -> dict[str, str]:
    """{TESTID: file_name} of the converted data-camera image archives in an investigation (manifest cached on disk)."""
    f = DIR / f"images_{acc}.json"
    if f.exists():
        return json.loads(f.read_text())
    with urllib.request.urlopen(urllib.request.Request(f"{BASE}/repo/investigations/{acc}", headers=UA), timeout=120) as r:
        rec = json.load(r)
    out = {}
    for e in rec.get("added") or []:
        name = e.get("file_name") or ""
        flat = norm(name)
        if not name.lower().endswith(".zip") or "CONVERTED" not in flat:
            continue
        m = re.search(r"(?<![0-9])([0-9]{5}[A-Z]+[0-9]+)", re.sub(r"[^A-Za-z0-9]+CONVERTED.*|CONVERTED", " ", flat))
        if m:
            out.setdefault(m.group(1), name)
    DIR.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(out))
    return out


def _dir(acc: str, test: str) -> Path:
    return FRAMES / acc / norm(test)


def status(acc: str, test: str) -> dict:
    """ready (with frame urls and times) / queued / preparing / failed / missing / unavailable."""
    t = norm(test)
    m = _dir(acc, t) / "meta.json"
    if m.exists():
        meta = json.loads(m.read_text())
        return {"test": t, "status": "ready", **meta,
                "frames": [{"url": f"/frame/{acc}/{t}/{f['file']}", "t": f["t"]} for f in meta["frames"]]}
    with _lock:
        st = _jobs.get((acc, t))
    if st:
        return {"test": t, "status": st.split(":")[0], "detail": st}
    try:
        has = t in archives(acc)
    except Exception as e:  # noqa: BLE001 - PSI unreachable: say so, try again on the next request
        return {"test": t, "status": "unavailable", "detail": f"could not read the PSI manifest: {e}"}
    return {"test": t, "status": "missing" if has else "unavailable"}


def request(acc: str, test: str, ignition_gmt: str | None, flame_s: float | None) -> dict:
    """Status of a test's frames; queues their preparation if they are not there yet."""
    global _worker
    st = status(acc, test)
    if st["status"] != "missing":
        return st
    if not _tool("ffmpeg"):
        return {**st, "status": "unavailable", "detail": "ffmpeg is not installed on the server"}
    with _lock:
        if len(_queue) >= MAX_QUEUE:
            return {**st, "status": "unavailable", "detail": "busy preparing other tests; try again in a minute"}
        _jobs[(acc, st["test"])] = "queued"
        _queue.append((acc, st["test"], ignition_gmt, flame_s))
        if not (_worker and _worker.is_alive()):
            _worker = threading.Thread(target=_work, daemon=True)
            _worker.start()
    return {**st, "status": "queued"}


def _work():
    while True:
        with _lock:
            if not _queue:
                return
            acc, test, ign, flame_s = _queue.pop(0)
            _jobs[(acc, test)] = "preparing"
        try:
            prepare(acc, test, ign, flame_s)
            with _lock:
                _jobs.pop((acc, test), None)
        except Exception as e:  # noqa: BLE001
            with _lock:
                _jobs[(acc, test)] = f"failed: {e}"[:200]


def _clock(s: str) -> float | None:
    """Seconds since midnight from a frame name (20210517_155831.966_...) or a timestamp (2021-05-17 15:58:17)."""
    m = re.search(r"\d{8}_(\d\d)(\d\d)(\d\d)\.(\d+)", s) or re.search(r"(\d\d):(\d\d):(\d\d)(?:\.(\d+))?", s)
    if not m:
        return None
    return int(m[1]) * 3600 + int(m[2]) * 60 + int(m[3]) + (float("0." + m[4]) if m[4] else 0.0)


def _member(url: str, info: zipfile.ZipInfo) -> bytes:
    """One file out of the remote zip: fetch its local header + data with a single Range request and inflate it."""
    head = 30 + len(info.filename.encode()) + 128   # fixed header + name + room for the extra field
    blob = fetch_range(url, info.header_offset, info.header_offset + head + info.compress_size)
    if blob[:4] != b"PK\x03\x04":
        raise RuntimeError("unexpected zip layout")
    n, e = struct.unpack("<HH", blob[26:30])
    data = blob[30 + n + e:30 + n + e + info.compress_size]
    return data if info.compress_type == 0 else zlib.decompress(data, -15)


def prepare(acc: str, test: str, ignition_gmt: str | None = None, flame_s: float | None = None) -> dict:
    """Fetch and convert one test's frames; returns the metadata. Raises on failure."""
    test = norm(test)
    name = archives(acc).get(test)
    if not name:
        raise RuntimeError("no converted image archive for this test in PSI")
    t0 = time.time()
    url = presign(acc, name)
    with zipfile.ZipFile(io.BufferedReader(HttpFile(url), 1 << 20)) as z:
        frames = sorted(((c, i) for i in z.infolist() if i.filename.lower().endswith((".tif", ".tiff"))
                         for c in [_clock(Path(i.filename).name)] if c is not None), key=lambda x: x[0])
    if len(frames) < 4:
        raise RuntimeError("the image archive has no timestamped frames")
    ign = _clock(ignition_gmt) if ignition_gmt else None
    if ign is None or not (frames[0][0] - 5 <= ign <= frames[-1][0]):
        ign, how = frames[0][0], "start of the image sequence (no usable ignition time)"
    else:
        how = "ignition time in the experiment table (flight event log)"
    end = min(frames[-1][0], ign + (float(flame_s) if flame_s else 30.0) + TAIL_S)
    start = max(frames[0][0], ign + LEAD_S)   # frames before ignition are long exposures with the chamber lights on (white)
    picked, seen = [], set()
    for k in range(N_FRAMES):   # evenly spaced target times -> nearest frame, without repeats
        want = start + (end - start) * k / (N_FRAMES - 1)
        c, info = min(frames, key=lambda f: abs(f[0] - want))
        if info.filename not in seen:
            seen.add(info.filename); picked.append((c, info))
    out = _dir(acc, test)
    tmp = out.with_name(out.name + ".tmp")
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True)

    def one(job):
        k, (c, info) = job
        tif = tmp / f"{k:02d}.tif"
        tif.write_bytes(_member(url, info))
        subprocess.run([_tool("ffmpeg"), "-v", "error", "-y", "-i", str(tif), "-vf", f"scale={WIDTH}:-2", "-q:v", "4", str(tmp / f"{k:02d}.jpg")],
                       check=True, capture_output=True, timeout=120)
        tif.unlink()
        return {"file": f"{k:02d}.jpg", "t": round(c - ign, 1), "source_frame": Path(info.filename).name}

    try:
        with ThreadPoolExecutor(WORKERS) as ex:
            listed = list(ex.map(one, enumerate(picked)))
        meta = {"source_file": name, "camera": "ACME data camera (colour), converted TIFF frames", "frames": listed,
                "t0_is": how, "flame_duration_s": flame_s, "frames_in_archive": len(frames),
                "bytes": sum((tmp / f["file"]).stat().st_size for f in listed),
                "prepared": time.strftime("%Y-%m-%d %H:%M"), "took_s": round(time.time() - t0)}
        (tmp / "meta.json").write_text(json.dumps(meta, indent=1))
        shutil.rmtree(out, ignore_errors=True)
        tmp.replace(out)
        return meta
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    import sqlite3
    from . import exptables, testdb
    acc, tests = sys.argv[1], sys.argv[2:]
    con = sqlite3.connect(f"file:{testdb.DB_PATH}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    table = exptables.resolve(con, acc)["table_name"]
    for t in tests:
        row = con.execute(f"SELECT ignition_gmt, flame_duration_s FROM {table} WHERE test_id = ?", (norm(t),)).fetchone()
        try:
            m = prepare(acc, t, row[0] if row else None, row[1] if row else None)
            print(f"{norm(t)}: {len(m['frames'])} frames, t = {m['frames'][0]['t']} .. {m['frames'][-1]['t']} s, "
                  f"{m['bytes'] / 1e6:.1f} MB, took {m['took_s']} s")
        except Exception as e:  # noqa: BLE001
            print(f"{norm(t)}: FAILED - {e}")
