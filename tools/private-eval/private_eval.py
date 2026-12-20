"""Private test set: how well ReGlyph reads the user's own corrected lines.

    python private_eval.py [DATA] --out FOLDER [--lexicon FILE | --no-lexicon] [--compare REPORT]
    python private_eval.py [DATA] --reports FOLDER [...]

With --reports, each run writes a new ``private-eval-<date>-<time>`` folder in
FOLDER and is compared with the run before it; DATA, when not given, is the
newest ``reglyph-corrections*.zip`` in FOLDER, else ReGlyph's own record. The
double-click starters (private-eval.bat, private-eval.command) run it so.

DATA is what the record of corrections keeps (ADR 0018): the zip that
"Export..." in the Plugins panel writes, or a folder holding ``index.jsonl``
and ``lines/``. Without DATA the record in ReGlyph's own data folder is read.

Every line picture is read again by the current OCR pipeline (the same
models, preparation, detection and recognition as the app), and the reading
is compared with the text the user typed:

  recorded   what OCR read when the line was corrected (always wrong: that is
             why it was corrected)
  now        what the current pipeline reads
  lexicon    ``now`` with the personal word list applied, as the app shows it

The character error rate (edits / characters, spaces ignored) is given for
all lines and for fax, scan and photo lines apart. With --compare, a report
written earlier is compared line by line (better, worse, the same).

The report holds the user's own text, so it is written only to FOLDER, which
must lie outside this repository; it is never meant for docs/ or a commit.
This script needs only reglyph_core, OpenCV and NumPy, so ReGlyph's own Python
runs it too (docs/private-testset.md).
"""

from __future__ import annotations

import argparse
import json
import os
import statistics
import subprocess
import sys
import time
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

KINDS = ("fax", "scan", "photo")
WORST = 50  # lines listed in the Markdown report


@dataclass
class Entry:
    id: str
    text: str
    read: str
    kind: str
    dpi: int
    png: bytes


@dataclass
class Bucket:
    lines: int = 0
    chars: int = 0
    edits: dict = field(default_factory=lambda: {"recorded": 0, "now": 0, "lexicon": 0})
    right: dict = field(default_factory=lambda: {"recorded": 0, "now": 0, "lexicon": 0})


def levenshtein(a: str, b: str) -> int:
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


def squash(s: str) -> str:
    """Spaces do not count: OCR drops some between scripts and the layout puts them back."""
    return "".join(s.split())


def edits(reading: str, text: str) -> int:
    return levenshtein(squash(text), squash(reading))


def bootstrap() -> None:
    """Make ``reglyph_core`` importable when started with the Mac app's own Python
    (``ReGlyph.app/Contents/Resources/reglyph-core/runtime/bin/python3``), as the
    app's reglyph_core_main.py does; in the development setup it already is."""
    try:
        import reglyph_core  # noqa: F401
        return
    except ImportError:
        pass
    core = Path(sys.executable).resolve().parents[2]  # reglyph-core/runtime/bin/python3
    site = core / "site-packages"
    if site.is_dir():
        sys.path.insert(0, str(site))
        os.environ["REGLYPH_BUNDLE_DIR"] = os.environ.get("REGLYPH_BUNDLE_DIR") or str(core)


# --- reading the data ----------------------------------------------------------


def default_record() -> Path:
    from reglyph_core.rpc.server import default_data_dir

    return default_data_dir() / "training"


def load(data: Path) -> list[Entry]:
    """The entries of a record (zip or folder); those whose picture is missing are left out."""
    if data.is_file():
        with zipfile.ZipFile(data) as z:
            names = set(z.namelist())
            index = z.read("index.jsonl").decode("utf-8") if "index.jsonl" in names else ""
            pics = {n: z.read(n) for n in names if n.startswith("lines/") and n.endswith(".png")}
    elif (data / "index.jsonl").is_file():
        index = (data / "index.jsonl").read_text("utf-8")
        pics = {f"lines/{p.name}": p.read_bytes() for p in (data / "lines").glob("*.png")}
    else:
        raise FileNotFoundError(f"no index.jsonl in {data}")
    out = []
    for raw in index.splitlines():
        try:
            e = json.loads(raw)
        except json.JSONDecodeError:
            continue
        png = pics.get(f"lines/{e.get('id')}.png")
        if png is None or not e.get("text"):
            continue
        kind = e.get("kind") if e.get("kind") in KINDS else "scan"
        out.append(Entry(str(e["id"]), e["text"], e.get("read", ""), kind, int(e.get("dpi") or 0), png))
    return out


def load_lexicon(path: Path | None):
    from reglyph_core.ocr.user_lexicon import Lexicon, parse

    if path is None or not path.is_file():
        return Lexicon()
    return parse(path.read_text("utf-8", errors="replace"))


# --- reading the lines ---------------------------------------------------------


def as_dict(line) -> dict:
    """An OcrLine as the OCR worker hands it to the app (what the word list works on)."""
    def char(c):
        out = {"char": c.char, "quad": [list(p) for p in c.quad], "confidence": c.confidence}
        if c.flags:
            out["flags"], out["alternatives"] = list(c.flags), list(c.alternatives)
        return out

    return {"text": line.text, "quad": [list(p) for p in line.quad], "confidence": line.confidence,
            "chars": [char(c) for c in line.chars]}


def read_line(pipe, png: bytes) -> list[dict]:
    """The pieces OCR finds in a line picture, left to right."""
    import cv2
    import numpy as np

    img = cv2.imdecode(np.frombuffer(png, np.uint8), cv2.IMREAD_COLOR)
    if img is None:
        return []
    lines = pipe.run(img)
    if not lines:  # nothing detected: read the whole picture as one line
        h, w = img.shape[:2]
        quad = np.array([[0, 0], [w, 0], [w, h], [0, h]], np.float32)
        lines = pipe.recognize_quads(pipe.prepare(img), [quad])
    return sorted((as_dict(ln) for ln in lines if ln.text), key=lambda d: min(p[0] for p in d["quad"]))


def evaluate(entries: list[Entry], pipe, lex, progress=None) -> dict:
    from reglyph_core.ocr.user_lexicon import apply_line

    buckets = {k: Bucket() for k in ("all", *KINDS)}
    lines, ms = [], []
    for n, e in enumerate(entries, 1):
        t = time.perf_counter()
        pieces = read_line(pipe, e.png)
        ms.append((time.perf_counter() - t) * 1000)
        now = " ".join(p["text"] for p in pieces)
        fixed = " ".join(apply_line(p, lex)["text"] for p in pieces) if lex else now
        readings = {"recorded": e.read, "now": now, "lexicon": fixed}
        errs = {k: edits(v, e.text) for k, v in readings.items()}
        for b in (buckets["all"], buckets[e.kind]):
            b.lines += 1
            b.chars += len(squash(e.text))
            for k in readings:
                b.edits[k] += errs[k]
                b.right[k] += errs[k] == 0
        lines.append({"id": e.id, "kind": e.kind, "dpi": e.dpi, "text": e.text, **readings,
                      "edits": errs})
        if progress:
            progress(n, len(entries))
    summary = {}
    for name, b in buckets.items():
        if not b.lines:
            continue
        summary[name] = {"lines": b.lines, "chars": b.chars,
                         **{f"cer_{k}": round(v / b.chars, 4) if b.chars else 0.0 for k, v in b.edits.items()},
                         **{f"right_{k}": v for k, v in b.right.items()}}
    return {"summary": summary, "lines": lines,
            "ms_per_line": round(statistics.median(ms), 1) if ms else 0.0}


# --- comparing and writing -----------------------------------------------------


def compare(now: dict, before: dict) -> dict:
    """Line by line against an earlier report (by line id, on the shown reading)."""
    old = {ln["id"]: ln["edits"]["lexicon"] for ln in before.get("lines", [])}
    out = {"better": 0, "worse": 0, "same": 0, "new": 0, "worse_ids": []}
    for ln in now["lines"]:
        if ln["id"] not in old:
            out["new"] += 1
            continue
        d = ln["edits"]["lexicon"] - old[ln["id"]]
        key = "better" if d < 0 else "worse" if d > 0 else "same"
        out[key] += 1
        if d > 0:
            out["worse_ids"].append(ln["id"])
    out["cer_before"] = before.get("summary", {}).get("all", {}).get("cer_lexicon")
    return out


def pct(v) -> str:
    return "–" if v is None else f"{100 * v:.2f}%"


def markdown(r: dict) -> str:
    s = r["summary"]
    out = ["# ReGlyph private test set", "",
           f"{r['time']} · models `{r['models']}` · word list: {r['lexicon_words']} entries · "
           f"{r['ms_per_line']} ms per line (median)", "",
           "| Lines | n | Characters | Recorded CER | Now CER | With word list | Right as shown |",
           "| --- | --- | --- | --- | --- | --- | --- |"]
    for name in ("all", *KINDS):
        if name in s:
            b = s[name]
            out.append(f"| {name} | {b['lines']} | {b['chars']} | {pct(b['cer_recorded'])} | {pct(b['cer_now'])} | "
                       f"{pct(b['cer_lexicon'])} | {b['right_lexicon']}/{b['lines']} |")
    if r.get("compare"):
        c = r["compare"]
        out += ["", f"Against the earlier report (CER {pct(c['cer_before'])}): {c['better']} better, "
                    f"{c['worse']} worse, {c['same']} the same, {c['new']} new."]
    wrong = sorted((ln for ln in r["lines"] if ln["edits"]["lexicon"]), key=lambda ln: -ln["edits"]["lexicon"])
    if wrong:
        out += ["", f"## Still wrong ({len(wrong)}{', the first ' + str(WORST) if len(wrong) > WORST else ''})", "",
                "| id | kind | Right | Read now |", "| --- | --- | --- | --- |"]
        cell = lambda t: t.replace("|", "\\|")  # noqa: E731
        out += [f"| {ln['id']} | {ln['kind']} | {cell(ln['text'])} | {cell(ln['lexicon'])} |" for ln in wrong[:WORST]]
    return "\n".join(out) + "\n"


def repo_root() -> Path | None:
    here = Path(__file__).resolve().parent
    try:
        top = subprocess.run(["git", "-C", str(here), "rev-parse", "--show-toplevel"], capture_output=True,
                             text=True, timeout=10).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        top = ""
    return Path(top).resolve() if top else None


def inside(path: Path, repo: Path | None) -> bool:
    path = path.expanduser().resolve()
    return bool(repo) and (path == repo or repo in path.parents)


def check_out(out: Path, repo: Path | None) -> None:
    if inside(out, repo):
        raise SystemExit(f"--out must be outside the repository ({repo}): the report holds your own text")


def reports_home(folder: Path, repo: Path | None) -> Path:
    """Where --reports puts its runs: FOLDER, or Documents when FOLDER is in the repository."""
    if not inside(folder, repo):
        return folder.expanduser().resolve()
    home = Path.home() / "Documents" / "ReGlyph private test set"
    print(f"{folder} is in the repository; the reports go to {home}", file=sys.stderr)
    return home


def last_report(home: Path) -> Path | None:
    runs = sorted(home.glob("private-eval-*/report.json"))
    return runs[-1] if runs else None


def newest_export(home: Path) -> Path | None:
    zips = sorted(home.glob("reglyph-corrections*.zip"), key=lambda p: p.stat().st_mtime)
    return zips[-1] if zips else None


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("data", nargs="?", type=Path, help="exported zip or folder (default: ReGlyph's own record)")
    where = ap.add_mutually_exclusive_group(required=True)
    where.add_argument("--out", type=Path, help="folder for report.json and report.md")
    where.add_argument("--reports", type=Path, help="folder holding one dated report folder per run")
    ap.add_argument("--lexicon", type=Path, help="word list file (default: ReGlyph's own lexicon.txt)")
    ap.add_argument("--no-lexicon", action="store_true", help="do not apply a word list")
    ap.add_argument("--compare", type=Path, help="an earlier report.json to compare with")
    args = ap.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):  # the text is the user's own: CJK on any console
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    repo = repo_root()
    home = None
    if args.reports:
        home = reports_home(args.reports, repo)
        args.out = home / time.strftime("private-eval-%Y%m%d-%H%M%S")
        n = 2
        while args.out.exists():  # two runs in the same second
            args.out = home / f"{time.strftime('private-eval-%Y%m%d-%H%M%S')}-{n}"
            n += 1
        args.compare = args.compare or last_report(home)
    check_out(args.out, repo)
    bootstrap()

    data = args.data or (home and newest_export(home)) or default_record()
    print(f"data: {data}", file=sys.stderr)
    try:
        entries = load(data)
    except (FileNotFoundError, zipfile.BadZipFile, KeyError):
        entries = []
    if not entries:
        print(f"no corrected lines in {data}\n"
              "（沒有修正記錄：請先在 ReGlyph 的「外掛」面板開啟修正記錄，再修正幾行辨識文字。）", file=sys.stderr)
        return 1
    if args.no_lexicon:
        lex_path = None
    else:
        from reglyph_core.rpc.server import default_data_dir

        lex_path = args.lexicon or default_data_dir() / "lexicon.txt"
    lex = load_lexicon(lex_path)

    from reglyph_core.ocr.models import find_models
    from reglyph_core.ocr.pipeline import OcrPipeline

    models = find_models()
    if models is None:
        print("OCR models not found", file=sys.stderr)
        return 1
    pipe = OcrPipeline(models)

    def progress(n, total):
        if n == total or n % 20 == 0:
            print(f"  {n}/{total}", file=sys.stderr)

    r = evaluate(entries, pipe, lex, progress)
    r.update(time=time.strftime("%Y-%m-%d %H:%M"), models=models.id,
             lexicon_words=len(lex.words) + len(lex.pairs))
    if args.compare:
        r["compare"] = compare(r, json.loads(args.compare.read_text("utf-8")))
        r["compare"]["report"] = str(args.compare)
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "report.json").write_text(json.dumps(r, ensure_ascii=False, indent=1), "utf-8")
    md = markdown(r)
    (args.out / "report.md").write_text(md, "utf-8")
    print(md.split("\n## ")[0])
    print(f"report: {args.out / 'report.md'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
