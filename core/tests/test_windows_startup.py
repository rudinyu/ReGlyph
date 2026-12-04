"""How the Windows folder built on macOS starts (packaging/windows_cross, ADR 0005),
run here with this interpreter: the core comes up from sitecustomize, and its
worker processes stay ordinary Python."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
SITE = REPO / "packaging" / "windows_cross"
MODELS = REPO / "models"


@pytest.mark.skipif(os.name == "nt" or not (MODELS / "PP-OCRv5_server_rec.onnx").is_file(),
                    reason="needs a POSIX shell and the OCR models")
def test_the_core_starts_from_sitecustomize_with_working_workers(tmp_path):
    bundle = tmp_path / "core"
    bundle.mkdir()
    (bundle / "models").symlink_to(MODELS)
    exe = bundle / "reglyph-core"
    exe.write_text(f'#!/bin/sh\nexport PYTHONPATH="{SITE}"\nexport REGLYPH_BUNDLE_DIR="{bundle}"\n'
                   f'exec "{sys.executable}" "$@"\n')
    exe.chmod(0o755)
    env = {k: v for k, v in os.environ.items() if k != "REGLYPH_MODEL_DIR"}
    r = subprocess.run([sys.executable, str(REPO / "packaging" / "smoke_sidecar.py"), str(bundle)],
                       capture_output=True, text=True, timeout=120, env=env)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "smoke ok" in r.stdout  # a page tile came back from a worker process


def test_a_core_that_cannot_load_exits_instead_of_reading_requests(tmp_path):
    """An error left to ``site`` leaves the interpreter running the shell's
    requests as a script; it must end, and say what is missing."""
    broken = tmp_path / "reglyph_core" / "rpc"
    broken.mkdir(parents=True)
    (broken.parent / "__init__.py").write_text("")
    (broken / "__init__.py").write_text("")
    (broken / "server.py").write_text('raise ImportError("DLL load failed while importing _extra")\n')
    env = dict(os.environ, PYTHONPATH=os.pathsep.join([str(SITE), str(tmp_path)]))
    p = subprocess.Popen([sys.executable], env=env, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        assert p.wait(30) == 1  # with stdin still open, as the shell leaves it
        assert "vc_redist.x64.exe" in p.stderr.read().decode()
    finally:
        p.kill()
        p.stdin.close()
        p.stderr.close()
