"""Start a built sidecar, open a generated PDF, render one tile, and shut it down.

    python3 packaging/smoke_sidecar.py packaging/dist/reglyph-core

Uses only the standard library so it runs with any Python 3.
"""

import json
import os
import subprocess
import sys
import tempfile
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


def main() -> None:
    exe = Path(sys.argv[1]) / ("reglyph-core.exe" if os.name == "nt" else "reglyph-core")
    with tempfile.TemporaryDirectory() as tmp:
        pdf = Path(tmp) / "smoke.pdf"
        tiny_pdf(pdf)
        env = dict(os.environ, REGLYPH_CACHE_DIR=str(Path(tmp) / "cache"), REGLYPH_RENDER_WORKERS="2")
        t0 = time.perf_counter()
        p = subprocess.Popen([str(exe)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                             env=env, text=True, encoding="utf-8", bufsize=1)

        def read_until(pred, timeout=60):
            end = time.time() + timeout
            while time.time() < end:
                line = p.stdout.readline()
                if not line:
                    raise SystemExit(f"sidecar exited: {p.stderr.read()[-2000:]}")
                msg = json.loads(line)
                if pred(msg):
                    return msg
            raise SystemExit("timeout")

        ready = read_until(lambda m: m.get("method") == "core.ready")
        startup = time.perf_counter() - t0

        def call(i, method, **params):
            p.stdin.write(json.dumps({"jsonrpc": "2.0", "id": i, "method": method, "params": params}) + "\n")
            p.stdin.flush()
            m = read_until(lambda m: m.get("id") == i)
            if "error" in m:
                raise SystemExit(f"{method} failed: {m['error']}")
            return m["result"]

        info = call(1, "session.open", path=str(pdf))
        call(2, "view.set_visible", doc_id=info["doc_id"], first=0, last=0)
        tile = call(3, "page.render_tile", doc_id=info["doc_id"], page=0, scale=2.0, tx=0, ty=0)
        assert Path(tile["file"]).read_bytes()[:4] == b"\x89PNG", tile
        status = call(4, "ocr.status")
        assert status["available"], status  # models were bundled
        fonts = call(5, "fonts.status")  # font index module is bundled and answers
        assert fonts["faces"] >= 0, fonts
        p.stdin.close()
        p.wait(15)
        print(f"smoke ok: core {ready['params']['version']}, startup {startup * 1000:.0f} ms, "
              f"{info['page_count']} page, tile {tile['w']}x{tile['h']}, OCR {status['models']} "
              f"on {status['providers'][0]}")


if __name__ == "__main__":
    main()
