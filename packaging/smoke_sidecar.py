"""Start a built sidecar, open a generated PDF, render one tile, and shut it down.

    python3 packaging/smoke_sidecar.py packaging/dist/reglyph-core

Uses only the standard library so it runs with any Python 3.
"""

import json
import os
import queue
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import zlib
from pathlib import Path


def tiny_pdf(path: Path) -> None:
    content = b"BT /F1 24 Tf 72 720 Td (ReGlyph smoke test) Tj ET"
    objs = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
        b"/Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length %d /Filter /FlateDecode >>\nstream\n" % len(zlib.compress(content))
        + zlib.compress(content) + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out, offsets = bytearray(b"%PDF-1.7\n"), []
    for i, o in enumerate(objs, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % i + o + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1)
    out += b"".join(b"%010d 00000 n \n" % off for off in offsets)
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, xref)
    path.write_bytes(bytes(out))


TIMEOUT_S = 120  # per reply; a first start on Windows is slowed by the virus scanner


class Core:
    """The sidecar under test. Its output is read on a thread so that a core that
    stops answering fails the test, and its log goes to a file (an unread pipe
    could itself stop it)."""

    def __init__(self, exe: Path, env: dict, log: Path):
        self.log = log
        with log.open("wb") as err:
            self.p = subprocess.Popen([str(exe)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=err,
                                      env=env, text=True, encoding="utf-8", bufsize=1)
        self.lines: queue.Queue = queue.Queue()
        threading.Thread(target=self._read, daemon=True).start()
        self.next_id = 0

    def _read(self) -> None:
        for line in self.p.stdout:
            self.lines.put(line)
        self.lines.put(None)

    def fail(self, why: str):
        self.p.kill()
        tail = self.log.read_bytes()[-4000:].decode("utf-8", "replace")
        raise SystemExit(f"smoke failed: {why}\n--- core log ---\n{tail or '(empty)'}")

    def read_until(self, pred, what: str) -> dict:
        end = time.monotonic() + TIMEOUT_S
        while True:
            try:
                line = self.lines.get(timeout=max(0.0, end - time.monotonic()))
            except queue.Empty:
                self.fail(f"no {what} within {TIMEOUT_S} s")
            if line is None:
                self.fail(f"the core exited while waiting for {what}")
            msg = json.loads(line)
            if pred(msg):
                return msg

    def call(self, method: str, **params):
        self.next_id += 1
        i = self.next_id
        self.p.stdin.write(json.dumps({"jsonrpc": "2.0", "id": i, "method": method, "params": params}) + "\n")
        self.p.stdin.flush()
        m = self.read_until(lambda m: m.get("id") == i, f"reply to {method}")
        if "error" in m:
            self.fail(f"{method} failed: {m['error']}")
        return m["result"]


def main() -> None:
    exe = Path(sys.argv[1]) / ("reglyph-core.exe" if os.name == "nt" else "reglyph-core")
    tmp = Path(tempfile.mkdtemp())
    core = None
    try:
        pdf = tmp / "smoke.pdf"
        tiny_pdf(pdf)
        env = dict(os.environ, REGLYPH_CACHE_DIR=str(tmp / "cache"), REGLYPH_RENDER_WORKERS="2")
        t0 = time.perf_counter()
        core = Core(exe, env, tmp / "core.log")
        ready = core.read_until(lambda m: m.get("method") == "core.ready", "core.ready")
        startup = time.perf_counter() - t0

        info = core.call("session.open", path=str(pdf))
        core.call("view.set_visible", doc_id=info["doc_id"], first=0, last=0)
        tile = core.call("page.render_tile", doc_id=info["doc_id"], page=0, scale=2.0, tx=0, ty=0)
        assert Path(tile["file"]).read_bytes()[:4] == b"\x89PNG", tile
        status = core.call("ocr.status")
        assert status["available"], status  # models were bundled
        fonts = core.call("fonts.status")  # font index module is bundled and answers
        assert fonts["faces"] >= 0, fonts
        core.p.stdin.close()
        try:
            core.p.wait(30)
        except subprocess.TimeoutExpired:
            core.fail("the core did not exit when its input closed")
        print(f"smoke ok: core {ready['params']['version']}, startup {startup * 1000:.0f} ms, "
              f"{info['page_count']} page, tile {tile['w']}x{tile['h']}, OCR {status['models']} "
              f"on {status['providers'][0]}")
    finally:
        if core is not None and core.p.poll() is None:
            core.p.kill()
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    main()
