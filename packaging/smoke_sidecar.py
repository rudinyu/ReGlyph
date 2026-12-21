"""Start a built sidecar and use it the way the app does, then shut it down.

    python3 packaging/smoke_sidecar.py packaging/dist/reglyph-core [ReGlyph-formula-X.Y.Z.rgplugin [ReGlyph-layout-X.Y.Z.rgplugin]]

Every file lives under a folder whose name holds Chinese characters and a space
(Windows once stopped the core on such names), and so does the core's own data
folder, as a Chinese Windows user name puts it (OpenCV and FreeType cannot open
such paths on Windows; the core must not hand them any). The steps:

1. open a generated PDF, render a tile;
2. change a number in the native text, add a text, Save As, reopen the copy and
   find both; with a plugin file: install it and add formulas first;
3. open the rendered page as an image, OCR it, change the number in the image,
   save a PNG and read it back with OCR; save the image as a searchable PDF and find
   the number in it; turn it into a PDF and rebuild that page as text split into
   objects (with the layout model built in, or the layout plugin when given);
   close the core's input: it must exit, and every worker process with it;
4. run the command-line interface (find, info) on the same files.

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


def tiny_pdf(path: Path, content: bytes = b"BT /F1 24 Tf 72 720 Td (Invoice total 2026) Tj ET") -> None:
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


def descendants(pid: int) -> set[int]:
    """Every process started, directly or not, by ``pid``: the core's workers."""
    if os.name == "nt":
        cmd = ["powershell", "-NoProfile", "-Command",
               "Get-CimInstance Win32_Process | ForEach-Object { \"$($_.ProcessId) $($_.ParentProcessId)\" }"]
    else:
        cmd = ["ps", "-A", "-o", "pid=", "-o", "ppid="]
    children: dict[int, list[int]] = {}
    for row in subprocess.run(cmd, capture_output=True, text=True, check=True).stdout.splitlines():
        if len(row.split()) == 2:
            child, parent = map(int, row.split())
            children.setdefault(parent, []).append(child)
    found, todo = set(), [pid]
    while todo:
        for child in children.get(todo.pop(), []):
            if child not in found and child != pid:
                found.add(child)
                todo.append(child)
    return found


def alive(pid: int) -> bool:
    if os.name == "nt":  # os.kill(pid, 0) would end the process on Windows
        import _winapi

        try:
            h = _winapi.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        except OSError:
            return False
        try:
            return _winapi.GetExitCodeProcess(h) == 259  # STILL_ACTIVE
        finally:
            _winapi.CloseHandle(h)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def kill(pid: int) -> None:
    if os.name == "nt":
        subprocess.run(["taskkill", "/F", "/PID", str(pid)], capture_output=True)
    else:
        try:
            os.kill(pid, 9)
        except OSError:
            pass


def cli(exe: Path, env: dict, *args: str) -> str:
    """The packaged command-line interface; its output must come back as UTF-8 text.
    It must not start the JSON-RPC sidecar instead (which announces core.ready)."""
    r = subprocess.run([str(exe), *args], capture_output=True, env=env, timeout=TIMEOUT_S,
                       stdin=subprocess.DEVNULL)  # a sidecar started by mistake ends at once
    out, err = r.stdout.decode("utf-8", "replace"), r.stderr.decode("utf-8", "replace")
    if "core.ready" in out:
        raise SystemExit(f"smoke failed: reglyph {' '.join(args[:1])} started the sidecar, not the command")
    if r.returncode != 0:
        raise SystemExit(f"smoke failed: reglyph {' '.join(args[:1])} exited with {r.returncode}\n{err}")
    return out


def main() -> None:
    # The report names the CJK work folder; a Windows console may be cp1252.
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    exe = Path(sys.argv[1]) / ("reglyph-core.exe" if os.name == "nt" else "reglyph-core")
    plugin = Path(sys.argv[2]) if len(sys.argv) > 2 else None
    layout_plugin = Path(sys.argv[3]) if len(sys.argv) > 3 else None
    tmp = Path(tempfile.mkdtemp())
    core = None
    try:
        work = tmp / "測試 資料夾"  # non-ASCII and a space, as in a real Documents folder
        work.mkdir()
        pdf = work / "報價單 smoke.pdf"
        tiny_pdf(pdf)
        # the data folder of a user whose Windows name is Chinese: previews are written there
        env = dict(os.environ, REGLYPH_CACHE_DIR=str(tmp / "使用者 王小明" / "cache"), REGLYPH_RENDER_WORKERS="2")
        t0 = time.perf_counter()
        core = Core(exe, env, tmp / "core.log")
        ready = core.read_until(lambda m: m.get("method") == "core.ready", "core.ready")
        startup = time.perf_counter() - t0

        # 1. open and render
        info = core.call("session.open", path=str(pdf))
        doc = info["doc_id"]
        core.call("view.set_visible", doc_id=doc, first=0, last=0)
        tile = core.call("page.render_tile", doc_id=doc, page=0, scale=2.0, tx=0, ty=0)
        assert Path(tile["file"]).read_bytes()[:4] == b"\x89PNG", tile
        status = core.call("ocr.status")
        assert status["available"], status  # models were bundled
        fonts = core.call("fonts.rebuild")  # the installed fonts, for the image edit below
        assert fonts["faces"] > 0, fonts

        # 2. a native PDF edit, saved to a new file and read back
        found = core.call("edit.find", doc_id=doc, query="2026")["matches"]
        if len(found) != 1:
            core.fail(f"edit.find 2026: {len(found)} matches")
        # a regular expression runs in its own child process (spawned from the frozen core);
        # that process must also leave with the core, checked with the other workers below
        rx = core.call("edit.find", doc_id=doc, query=r"total (\d+)", regex=True, replacement=r"total \1!")
        if [m["replacement"] for m in rx["matches"]] != ["total 2026!"]:
            core.fail(f"regex edit.find: {rx}")
        done = core.call("edit.commit", doc_id=doc, selection=found[0]["selection"], text="2027")
        if done["status"] != "ok":
            core.fail(f"edit.commit: {done['status']} {done['detail']}")

        # text added where there was none; formulas, with the plugin that comes in a file of its own
        if any(p["installed"] for p in core.call("plugins.list")["plugins"]):
            core.fail("a plugin is installed that nobody installed")
        kinds = [("", "新增文字 2030")]
        if plugin:
            here = work / "公式 外掛.rgplugin"
            shutil.copyfile(plugin, here)
            got = core.call("plugins.install", path=str(here))["plugins"]
            # only this one: the layout plugin is listed, not installed yet, where its model is not built in
            formula = next((p for p in got if p["name"] == "formula"), None)
            if formula is None or not formula["available"] or formula["reason"]:
                core.fail(f"plugins.install: {got}")
            kinds += [("simple", "速度 = (a+b)/sqrt(2)"), ("math", r"\int_0^1 x^2\,dx"), ("chem", "2H2 + O2 -> 2H2O")]
        for k, (kind, text) in enumerate(kinds):
            box = {"x": 72, "y": 240 - 50 * k, "size": 14, "formula": kind}
            pv = core.call("insert.preview", doc_id=doc, page=0, box=box, text=text)
            if pv["status"] != "ok" or not Path(pv["formula_file"] if kind else pv["file"]).is_file():
                core.fail(f"insert.preview {text}: {pv['status']} {pv['detail']}")
            put = core.call("insert.commit", doc_id=doc, page=0, box=box, text=text)
            if put["status"] != "ok":
                core.fail(f"insert.commit {text}: {put['status']} {put['detail']}")
        edited = work / "報價單-修改.pdf"
        saved = core.call("session.save_as", doc_id=doc, path=str(edited))
        # resolved: temp folders have other spellings (/private/var on macOS, 8.3 names on Windows)
        assert Path(saved["path"]).resolve() == edited.resolve() and edited.read_bytes()[:5] == b"%PDF-", saved
        assert pdf.read_bytes()[:5] == b"%PDF-"  # the original is still there, never written
        again = core.call("session.open", path=str(edited))["doc_id"]
        if len(core.call("edit.find", doc_id=again, query="2027")["matches"]) != 1:
            core.fail("the saved copy does not hold the edit")
        if len(core.call("edit.find", doc_id=again, query="2030")["matches"]) != 1:
            core.fail("the saved copy does not hold the added text")
        core.call("view.set_visible", doc_id=again, first=0, last=0)
        page_png = core.call("page.render_tile", doc_id=again, page=0, scale=2.0, tx=0, ty=0)["file"]

        # 3. OCR and an image edit on the rendered page, saved as PNG and read back
        scan = work / "掃描 影像.png"
        shutil.copyfile(page_png, scan)
        img = core.call("session.open", path=str(scan))["doc_id"]
        lines = core.call("ocr.page", doc_id=img, page=0)["lines"]
        line = next((ln for ln in lines if "2027" in ln["text"]), None)
        if line is None:
            core.fail(f"OCR did not read 2027: {[ln['text'] for ln in lines]}")
        new_text = line["text"].replace("2027", "2028")
        pv = core.call("raster.preview", doc_id=img, page=0, line=line, text=new_text)
        if pv["status"] != "ok":
            core.fail(f"raster.preview: {pv['status']} {pv['detail']}")
        if not Path(pv["file"]).is_file():
            core.fail(f"raster.preview wrote no picture: {pv['file']}")
        core.call("raster.commit", doc_id=img, page=0, line=line, text=new_text)
        scan_out = work / "掃描-修改.png"
        core.call("session.save_as", doc_id=img, path=str(scan_out))
        back = core.call("session.open", path=str(scan_out))["doc_id"]
        reread = [ln["text"] for ln in core.call("ocr.page", doc_id=back, page=0)["lines"]]
        if not any("2028" in t for t in reread):
            core.fail(f"the saved image does not read 2028: {reread}")
        tif = work / "掃描-修改.tif"  # written by OpenCV, not PyMuPDF
        core.call("session.save_as", doc_id=img, path=str(tif))
        if not tif.is_file() or tif.stat().st_size < 1000:
            core.fail("the image was not saved as TIFF")

        # an image saved as a PDF carries what OCR read as invisible text (ADR 0014)
        searchable = work / "掃描 可搜尋.pdf"
        got = core.call("session.save_as", doc_id=back, path=str(searchable), text_layer="read")
        if not got["text_lines"]:
            core.fail(f"the searchable PDF has no text layer: {got}")
        found_pdf = core.call("session.open", path=str(searchable))["doc_id"]
        if not core.call("edit.find", doc_id=found_pdf, query="2028")["matches"]:
            core.fail("the number cannot be found in the searchable PDF")
        # the layout model: built in, or installed from its plugin file (ADR 0015)
        if layout_plugin:
            here = work / "版面 外掛.rgplugin"
            shutil.copyfile(layout_plugin, here)
            got = core.call("plugins.install", path=str(here))["plugins"]
            lay = next((p for p in got if p["name"] == "layout"), None)
            if lay is None or not lay["available"] or lay["reason"]:
                core.fail(f"plugins.install layout: {got}")
        # an image turned into a PDF, rebuilt as text, the rest split into objects
        copy = core.call("session.to_pdf", doc_id=back)["path"]
        rebuilt = core.call("session.open", path=copy)["doc_id"]
        r = core.call("page.rebuild", doc_id=rebuilt, page=0, objects=True)
        if r["status"] != "ok" or not r["lines"]:
            core.fail(f"page.rebuild with objects: {r}")
        split = work / "重建 物件.pdf"
        if core.call("session.save_as", doc_id=rebuilt, path=str(split))["conflicts"]:
            core.fail("the rebuilt page could not be saved")

        workers = descendants(core.p.pid)
        if not workers:
            core.fail("the core shows no worker processes")
        core.p.stdin.close()
        try:
            core.p.wait(30)
        except subprocess.TimeoutExpired:
            core.fail("the core did not exit when its input closed")
        # The workers must follow it: a leftover worker keeps the user's files open.
        end = time.monotonic() + 15
        while (left := {w for w in workers if alive(w)}) and time.monotonic() < end:
            time.sleep(0.25)
        if left:
            for w in left:
                kill(w)
            raise SystemExit(f"smoke failed: {len(left)} of {len(workers)} worker processes outlived the core")

        # 4. the command-line interface on the same files
        found_cli = cli(exe, env, "find", str(edited), "2027")
        assert found_cli.startswith("p.1\t") and "2027" in found_cli, found_cli
        kind = json.loads(cli(exe, env, "info", str(edited)))
        assert kind["kind"] == "pdf" and kind["pages"] == 1, kind
        same = json.loads(cli(exe, env, "compare", str(pdf), str(pdf), "--json"))
        assert same["changed_pages"] == [] and not same["mismatch"], same
        boxed = work / "遮住 smoke.pdf"  # an amount under a white box drawn after it
        tiny_pdf(boxed, b"BT /F1 24 Tf 72 720 Td (Invoice total 2026) Tj ET 1 1 1 rg 60 710 300 40 re f")
        covers = json.loads(cli(exe, env, "covers", str(boxed), "--json"))
        assert [(c["kind"], c["movable"]) for c in covers] == [("shape", True)], covers
        moved = json.loads(cli(exe, env, "send-behind", str(boxed), "--all", "-o", str(work / "露出.pdf"),
                               "--verify", "--json"))
        assert moved["moved"] == 1 and moved["verify"]["ok"], moved

        print(f"smoke ok: core {ready['params']['version']}, startup {startup * 1000:.0f} ms, "
              f"tile {tile['w']}x{tile['h']}, OCR {status['models']} on {status['providers'][0]}, "
              f"{fonts['faces']} font faces; PDF edit, added text{', plugin and formulas' if plugin else ''}, regex search, image edit, OCR, searchable PDF, rebuild into objects{' with the layout plugin' if layout_plugin else ''}, Save As and CLI (with send-behind) under {work.name}")
    finally:
        if core is not None and core.p.poll() is None:
            core.p.kill()
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    main()
