"""The core speaks UTF-8 to the shell whatever the system's code page is
(Windows: cp950, cp1252 …), or a Chinese file name stops it."""

import json
import os
import subprocess
import sys


def test_a_chinese_file_name_arrives_whole_under_a_western_code_page(tmp_path):
    env = dict(os.environ, PYTHONIOENCODING="cp1252", PYTHONUTF8="0", REGLYPH_FONT_SCAN="0",
               REGLYPH_CACHE_DIR=str(tmp_path / "cache"), REGLYPH_RENDER_WORKERS="1")
    path = str(tmp_path / "滴滴电子发票去機場.pdf")  # not there: the error names the path it got
    request = {"jsonrpc": "2.0", "id": 1, "method": "session.open", "params": {"path": path}}
    r = subprocess.run([sys.executable, "-m", "reglyph_core.rpc.server"], env=env, timeout=60,
                       input=(json.dumps(request, ensure_ascii=False) + "\n").encode(), capture_output=True)
    replies = [json.loads(line) for line in r.stdout.decode("utf-8").splitlines()]
    answer = next((m for m in replies if m.get("id") == 1), None)
    assert answer is not None, r.stderr.decode("utf-8", "replace")[-1500:]
    assert "滴滴电子发票去機場" in json.dumps(answer, ensure_ascii=False)
    r.stderr.decode("utf-8")  # the shell reads the log as UTF-8 too


def test_workers_are_not_handed_the_rpc_pipe():
    """Requests are read from a private copy of stdin; fd 0, which new worker
    processes receive, is the null device (on Windows they hang on the pipe)."""
    script = """
import os, stat, subprocess, sys
from reglyph_core.rpc import server

class Fake:
    def __init__(self, out):
        self.out = out

    def serve(self, stream):
        child = subprocess.run([sys.executable, "-c", "import sys; print(len(sys.stdin.buffer.read()))"],
                               capture_output=True, text=True).stdout.strip()
        self.out.write(f"{stat.S_ISCHR(os.fstat(0).st_mode)} {child} {stream.readline().strip()}\\n")

server.Server = Fake
server.main()
"""
    r = subprocess.run([sys.executable, "-c", script], input="請求\n".encode(), capture_output=True, timeout=60)
    assert r.returncode == 0, r.stderr.decode(errors="replace")
    assert r.stdout.decode("utf-8").split() == ["True", "0", "請求"]


def test_the_command_line_writes_utf8_under_a_western_code_page(tmp_path):
    """On Windows, output to a pipe is encoded in the system's code page unless
    the command says otherwise: a Chinese file name in a report stopped it."""
    import pymupdf

    folder = tmp_path / "測試 資料夾"
    folder.mkdir()
    pdf = folder / "報價單.pdf"
    d = pymupdf.open()
    p = d.new_page()
    p.insert_text((80, 120), "Total 2026", fontname="helv", fontsize=20)
    p.draw_rect(pymupdf.Rect(70, 100, 300, 128), color=None, fill=(1, 1, 1))
    d.save(pdf)
    env = dict(os.environ, PYTHONIOENCODING="cp1252", PYTHONUTF8="0", REGLYPH_FONT_SCAN="0",
               REGLYPH_CACHE_DIR=str(tmp_path / "cache"))

    def cli(*args):
        r = subprocess.run([sys.executable, "-m", "reglyph_core.cli", *args], env=env, capture_output=True,
                           timeout=120, stdin=subprocess.DEVNULL)
        return r.returncode, r.stdout.decode("utf-8"), r.stderr.decode("utf-8")

    code, out, err = cli("send-behind", str(pdf), "--all", "-o", str(folder / "露出.pdf"), "--json")
    assert code == 0, err
    assert json.loads(out)["output"].endswith("露出.pdf")
    code, out, err = cli("send-behind", str(pdf), "--all", "-o", str(folder / "露出2.pdf"))
    assert code == 0 and "露出2.pdf" in err, err  # the summary names the written file
    code, out, err = cli("edit", str(pdf), "--find", "2026", "--replace", "2027", "-o", str(folder / "改.pdf"),
                         "--no-font-index", "--json")
    assert code in (0, 2) and "改.pdf" in out, err
