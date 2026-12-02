"""Fuzzing (plan section 14): damaged PDFs must fail cleanly, never crash or hang."""

from __future__ import annotations

import random
import subprocess
import sys
import textwrap


def test_damaged_pdfs_fail_cleanly(testset, tmp_path):
    src, _ = testset["cff_identity_h"]
    data = src.read_bytes()
    rng = random.Random(10)
    files = []
    for k in range(40):
        b = bytearray(data)
        kind = k % 4
        if kind == 0:  # flip bytes
            for _ in range(rng.randint(1, 50)):
                b[rng.randrange(len(b))] = rng.randrange(256)
        elif kind == 1:  # truncate
            b = b[:rng.randrange(len(b))]
        elif kind == 2:  # zero a block
            i = rng.randrange(len(b))
            b[i:i + rng.randint(16, 4096)] = bytes(min(len(b) - i, 4096))
        else:  # duplicate a slice somewhere else
            i, j = rng.randrange(len(b)), rng.randrange(len(b))
            b[j:j] = b[i:i + rng.randint(16, 2048)]
        f = tmp_path / f"fuzz_{k:02d}.pdf"
        f.write_bytes(bytes(b))
        files.append(str(f))
    # in a child process: a crash in the PDF library must not take the test runner down unnoticed
    code = textwrap.dedent("""
        import sys, tempfile, json
        from pathlib import Path
        from reglyph_core.document.opener import probe
        from reglyph_core.rpc.protocol import RpcFailure
        from reglyph_core.session.edit_session import EditSession, SessionError
        out = {}
        for f in sys.argv[1:]:
            try:
                info = probe(Path(f))
                s = EditSession(Path(f), Path(tempfile.mkdtemp()))
                for pno in range(min(2, s.doc.page_count)):
                    s.doc[pno].get_pixmap(dpi=36)
                    s.select(pno, 100, 700)
                s.find("12")
                s.close()
                out[f] = "ok"
            except (RpcFailure, SessionError, ValueError, RuntimeError) as e:
                out[f] = "refused: " + type(e).__name__
        print(json.dumps(out))
    """)
    r = subprocess.run([sys.executable, "-c", code, *files], capture_output=True, text=True, errors="replace", timeout=300)
    assert r.returncode == 0, r.stderr[-2000:]
    import json

    results = json.loads(r.stdout.strip().splitlines()[-1])
    assert len(results) == len(files)
    assert any(v == "ok" for v in results.values())  # damage that MuPDF repairs still opens
