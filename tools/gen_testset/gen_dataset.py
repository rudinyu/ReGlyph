"""The phase 10 test dataset (architecture plan section 14).

Everything is synthetic, so every sample has known text, font, size, colour
and character positions, and accuracy can be measured automatically:

* scans/  one text line per PNG/JPEG, rendered with the product's own
          FreeType + HarfBuzz renderer at 150 / 200 / 300 dpi and degraded
          like a scan (blur, grain, 0-2 degree tilt, JPEG 50-95). Lines are
          Traditional Chinese, Simplified Chinese, English, mixed, and the
          Taiwan household / land registry vocabulary that OCR gets wrong most
          (謄, 戶, 籍, 繳, 釐 ...), with full- and half-width punctuation.
* native/ multi-page PDFs written with PyMuPDF (embedded subset fonts) with
          bookmarks, links, an image, table rules and a rotated page, to check
          that edits change nothing else.
* scans_edit/  for each scan line, the same line with one number (or, in
          lines without digits, one word) changed, drawn with exactly the same
          paper, tilt, blur, grain and JPEG: what a perfect edit would give.
          The change is a fixed function of the text, so adding it changes
          none of the original scans.
* index.json  every sample and its annotation (coordinates: image pixels,
          origin top-left, for scans; PDF user space for native documents).

Fonts are read from this machine (test fonts in REGLYPH_TEST_FONT_DIR, Latin
system fonts on macOS); nothing generated is committed. The Simplified lines
are converted from the Traditional ones with OpenCC t2s for test data only.

Usage:
    uv run --project core python tools/gen_testset/gen_dataset.py OUT_DIR [--lines 30] [--seed 7]
"""

from __future__ import annotations

import argparse
import json
import math
import os
import random
import re
import zlib
from pathlib import Path

import cv2
import numpy as np

from reglyph_core.render.text_renderer import FaceRef, RenderParams, composite, render

USER_FONTS = Path(os.environ.get("REGLYPH_TEST_FONT_DIR", Path.home() / "Library" / "Fonts"))
SYS = Path("/System/Library/Fonts")
SUP = SYS / "Supplemental"

CJK_FONTS = {
    "zh-Hant": [(USER_FONTS / "SourceHanSansTC-Regular.otf", 0), (USER_FONTS / "TW-Sung-98_1.ttf", 0),
                (USER_FONTS / "TW-Kai-98_1.ttf", 0)],
    "zh-Hans": [(USER_FONTS / "SourceHanSansSC-Regular.otf", 0)],
}
LATIN_FONTS = [(SYS / "Helvetica.ttc", 0), (SYS / "Times.ttc", 0), (SYS / "Courier.ttc", 0),
               (SYS / "Optima.ttc", 0), (SYS / "Palatino.ttc", 0), (SYS / "Avenir.ttc", 0),
               (SUP / "Arial.ttf", 0), (SUP / "Georgia.ttf", 0), (SUP / "Verdana.ttf", 0),
               (SUP / "Trebuchet MS.ttf", 0), (SUP / "Baskerville.ttc", 0), (SUP / "Futura.ttc", 0),
               (SUP / "Gill Sans.ttc", 0), (SUP / "Didot.ttc", 0)]

TC_WORDS = ("報告 營業 收入 資料 處理 會議 記錄 說明 發票 號碼 銀行 帳戶 金額 總計 數量 單價 臺灣 臺北市 學校 "
            "電話 檔案 簽名 證明 申請 審核 機關 單位 負責人 聯絡 地址 統一 編號 稅額 應付 實收 餘額 匯款 轉帳 "
            "憑證 會計 年度 預算 執行 進度 決議 事項 附件 規格 型號 供應商 採購 契約 驗收 保固 費用 員工 薪資 "
            "部門 業務 品質 專案 計畫 醫院 處方 健保 掛號 門診 執照 收據 價格 優惠 體育 經濟 關係 舉辦 選擇").split()
# Taiwan household / land registry vocabulary (plan section 14, item 5).
GOV_WORDS = ("戶籍謄本 戶口名簿 戶政事務所 地政事務所 土地登記 建物登記 謄本 繳納 繳費單 釐清 釐訂 籍貫 本籍 "
             "遷徙登記 戶長 印鑑證明 所有權狀 抵押權 地價稅 房屋稅 稅捐稽徵處 地號 建號 段小段 鄉鎮市區 "
             "村里鄰 國民身分證 統一編號 申請書 委託書 規費 收件 核發 戶役政 除戶 謄寫 繳款人 釐正").split()
EN_WORDS = ("Invoice Total Amount Due Payment Receipt Quantity Price Account Number Customer Order Date "
            "Delivery Address Contract Annual Report Revenue Balance Transfer Budget Project Schedule Approved "
            "Reference Description Subtotal Discount Shipping Warranty Department Manager Signature").split()
PUNCT_FULL, PUNCT_HALF = "，、。：；（）", ",.:;()"


def _number(rng: random.Random) -> str:
    kind = rng.choice(["money", "date", "phone", "plain", "pct"])
    if kind == "money":
        return f"NT$ {rng.randint(100, 999_999):,}.{rng.randint(0, 99):02d}"
    if kind == "date":
        return f"{rng.randint(100, 115)}年{rng.randint(1, 12)}月{rng.randint(1, 28)}日"
    if kind == "phone":
        return f"(0{rng.randint(2, 8)}){rng.randint(2000, 2999)}-{rng.randint(1000, 9999)}"
    if kind == "pct":
        return f"{rng.randint(1, 99)}.{rng.randint(0, 9)}%"
    return str(rng.randint(1, 99999))


def line_text(kind: str, rng: random.Random) -> str:
    if kind == "zh-Hant":
        ws = rng.sample(TC_WORDS, rng.randint(3, 6))
        return "".join(ws[:2]) + rng.choice(PUNCT_FULL[:3]) + "".join(ws[2:]) + rng.choice(["", "：" + _number(rng)])
    if kind == "gov":
        ws = rng.sample(GOV_WORDS, rng.randint(2, 4))
        return "、".join(ws) + rng.choice(["", "（" + _number(rng) + "）", "：" + _number(rng)])
    if kind == "en":
        ws = rng.sample(EN_WORDS, rng.randint(3, 6))
        return " ".join(ws) + rng.choice([": ", " - ", " "]) + _number(rng).replace("年", "/").replace("月", "/").replace("日", "")
    if kind == "mixed":
        return "".join(rng.sample(TC_WORDS, 2)) + " " + " ".join(rng.sample(EN_WORDS, 2)) + " " + _number(rng)
    raise ValueError(kind)


def _ps_name(path: Path, index: int) -> tuple[str, str]:
    import freetype

    f = freetype.Face(str(path), index=index)
    return (f.postscript_name or b"").decode(errors="replace"), (f.family_name or b"").decode(errors="replace")


_NUMBER = re.compile(r"\d(?:[\d,./:\-年月日()]*\d)?")


def edit_text(text: str, words: list[str]) -> tuple[str, list[int]] | None:
    """The edit a user would make: every digit of the line's last number moved
    by 3 (12,345.67 -> 45,678.90), or, without digits, one vocabulary word
    replaced by another of the same length. Deterministic (no random draws),
    same length. Returns the new text and the indexes of changed characters."""
    nums = list(_NUMBER.finditer(text))
    if nums:
        m = nums[-1]
        new = text[:m.start()] + "".join(str((int(c) + 3) % 10) if c.isdigit() else c for c in m.group()) + text[m.end():]
        return new, [i for i in range(len(text)) if text[i] != new[i]]
    h = zlib.crc32(text.encode())
    present = sorted({w for w in words if w in text}, key=lambda w: (-len(w), w))
    if not present:
        return None
    w = present[h % len(present)]
    others = sorted(x for x in set(words) if len(x) == len(w) and x not in text)
    if not others:
        return None
    r = others[(h // 7) % len(others)]
    k = text.index(w)
    new = text[:k] + r + text[k + len(w):]
    return new, [i for i in range(len(text)) if text[i] != new[i]]


def scan_sample(text: str, face: FaceRef, size_pt: float, dpi: int, rng: random.Random, script: str,
                edited: str | None = None):
    """One degraded line; with ``edited``, also the same line with that text,
    degraded identically (same random draws, in the same order as without)."""
    px = size_pt * dpi / 72
    color = rng.choice([(25, 25, 25), (40, 35, 30), (90, 40, 20), (20, 30, 110)])  # BGR
    p = RenderParams(face, px, color=color)
    r = render(text, p)
    margin = int(px * 1.5)
    w, h = int(r.advance) + 2 * margin, int(px * 3)
    paper = np.array([rng.randint(232, 250), rng.randint(232, 250), rng.randint(228, 248)], np.float32)
    bg = np.full((h, w, 3), paper, np.float32)
    yy, xx = np.mgrid[0:h, 0:w]
    bg += (xx / w * rng.uniform(-6, 6))[..., None] + (yy / h * rng.uniform(-6, 6))[..., None]
    bg = np.clip(bg, 0, 255).astype(np.uint8)
    origin = (float(margin), h * 0.62)
    top, bot = origin[1] - 0.88 * px, origin[1] + 0.12 * px

    def boxes(t: str, rr) -> list:
        # character boxes: pen positions from the renderer, vertical extent of the em box
        out = []
        for i in range(len(t)):
            x0 = origin[0] + rr.char_x[i]
            x1 = origin[0] + (rr.char_x[i + 1] if i + 1 < len(t) else rr.advance)
            out.append([[x0, top], [x1, top], [x1, bot], [x0, bot]])
        return out

    imgs = [composite(bg, r, p, origin)]
    ink = (composite(np.full((h, w, 3), 255, np.uint8), r, p.with_(color=(0, 0, 0)), origin) < 128).any(axis=2)
    ink = ink.astype(np.uint8) * 255
    quads = boxes(text, r)
    edit_quads = None
    if edited is not None:
        r2 = render(edited, p)
        imgs.append(composite(bg, r2, p, origin))
        edit_quads = boxes(edited, r2)
    # degrade like a scan
    angle = rng.uniform(-2.0, 2.0) if rng.random() < 0.6 else 0.0
    if angle:
        m = cv2.getRotationMatrix2D((w / 2, h / 2), angle, 1.0)
        imgs = [cv2.warpAffine(im, m, (w, h), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE) for im in imgs]
        ink = cv2.warpAffine(ink, m, (w, h), flags=cv2.INTER_NEAREST)
        quads = [[(m @ np.array([x, y, 1.0])).tolist() for x, y in q] for q in quads]
        if edit_quads:
            edit_quads = [[(m @ np.array([x, y, 1.0])).tolist() for x, y in q] for q in edit_quads]
    sigma = rng.uniform(0.0, 0.8)
    if sigma > 0.15:
        imgs = [cv2.GaussianBlur(im, (0, 0), sigma) for im in imgs]
    noise = np.random.default_rng(rng.randint(0, 2**31)).normal(0, rng.uniform(1.5, 5), imgs[0].shape)
    imgs = [np.clip(im.astype(np.float32) + noise, 0, 255).astype(np.uint8) for im in imgs]
    jpeg = rng.randint(50, 95) if rng.random() < 0.5 else None
    xs = [pt[0] for q in quads for pt in q]
    ys = [pt[1] for q in quads for pt in q]
    iy, ix = np.nonzero(ink)
    ink_box = [int(ix.min()), int(iy.min()), int(ix.max()) + 1, int(iy.max()) + 1]
    # the ink's minimum-area rectangle: the right reference for tilted lines
    rect = cv2.minAreaRect(np.stack([ix, iy], 1).astype(np.float32))
    ink_quad = cv2.boxPoints(rect).tolist()
    ann = {"text": text, "script": script, "font_path": face.path, "font_index": face.index,
           "size_pt": size_pt, "dpi": dpi, "size_px": px, "color_bgr": list(color), "rotation_deg": angle,
           "blur_sigma": sigma, "jpeg_quality": jpeg, "line_box": [min(xs), min(ys), max(xs), max(ys)], "ink_box": ink_box, "ink_quad": ink_quad,
           "char_quads": [{"char": c, "quad": q} for c, q in zip(text, quads)]}
    return imgs[0], jpeg, ann, (imgs[1] if edited is not None else None), edit_quads


def gen_scans(out: Path, n: int, rng: random.Random) -> list[dict]:
    import opencc

    t2s = opencc.OpenCC("t2s")
    (out / "scans").mkdir(parents=True, exist_ok=True)
    samples = []
    kinds = [("zh-Hant", "zh-Hant"), ("gov", "zh-Hant"), ("zh-Hans", "zh-Hans"), ("en", "en"), ("mixed", "zh-Hant")]
    latin = [f for f in LATIN_FONTS if f[0].exists()]
    for kind, script in kinds:
        for i in range(n):
            if kind == "zh-Hans":
                text = t2s.convert(line_text("zh-Hant", rng))
            else:
                text = line_text(kind, rng)
            pool = latin if kind == "en" else [f for f in CJK_FONTS[script] if f[0].exists()]
            if not pool:
                continue
            path, idx = pool[i % len(pool)]
            face = FaceRef(str(path), idx)
            words = TC_WORDS + GOV_WORDS if script == "zh-Hant" else [t2s.convert(x) for x in TC_WORDS]
            edit = edit_text(text, words)
            for dpi in (300, 200, 150):
                img, jpeg, ann, img2, quads2 = scan_sample(text, face, rng.choice([10.5, 12.0]), dpi, rng, script,
                                                           edit[0] if edit else None)
                name = f"{kind}_{i:03d}_{dpi}" + (".jpg" if jpeg else ".png")
                params = [cv2.IMWRITE_JPEG_QUALITY, jpeg] if jpeg else []
                cv2.imwrite(str(out / "scans" / name), img, params)
                ps, family = _ps_name(path, idx)
                sample = {"file": f"scans/{name}", "kind": kind, "postscript_name": ps, "family": family, **ann}
                if edit:
                    # the ideal result, saved losslessly (an exported edit is compared before any re-compression)
                    (out / "scans_edit").mkdir(exist_ok=True)
                    ename = f"scans_edit/{kind}_{i:03d}_{dpi}.png"
                    cv2.imwrite(str(out / ename), img2)
                    sample["edit"] = {"text": edit[0], "changed": edit[1], "file": ename,
                                      "quads": [quads2[k] for k in edit[1]]}
                samples.append(sample)
    return samples


def _subset(src: Path, text: str, dst: Path) -> Path:
    """MuPDF's subset_fonts() fails on Source Han Sans (CFF); subset with fontTools
    first, keeping glyph ids (as in Spike A)."""
    from fontTools import subset

    opts = subset.Options()
    opts.layout_features = ["*"]
    opts.name_IDs = ["*"]
    opts.retain_gids = True
    font = subset.load_font(str(src), opts)
    sub = subset.Subsetter(opts)
    sub.populate(text=text + " ")
    sub.subset(font)
    font.save(str(dst))
    font.close()
    return dst


def gen_native(out: Path, rng: random.Random) -> list[dict]:
    """PDFs with embedded subset fonts, plus objects that edits must not touch."""
    import opencc
    import pymupdf

    t2s = opencc.OpenCC("t2s")
    (out / "native").mkdir(parents=True, exist_ok=True)
    docs = []
    fonts = [("tc", USER_FONTS / "SourceHanSansTC-Regular.otf"), ("sc", USER_FONTS / "SourceHanSansSC-Regular.otf"),
             ("sung", USER_FONTS / "TW-Sung-98_1.ttf")]
    for label, font in fonts:
        if not font.exists():
            continue
        conv = t2s.convert if label == "sc" else (lambda x: x)
        # 1. plan the text of every page (so the font can be subset first)
        items: list[tuple[int, float, float, str, float]] = []  # page, x, y (top-down), text, size
        numbers, lines, toc = [], [], []
        for pno in range(3):
            y = 80
            title = conv(f"報告 {pno + 1}")
            items.append((pno, 60, y, title, 18))
            toc.append([1, title, pno + 1])
            y += 36
            for _ in range(10):
                t = conv(line_text(rng.choice(["zh-Hant", "gov", "mixed"]), rng))
                items.append((pno, 60, y, t, 11))
                lines.append({"page": pno, "text": t, "baseline_user": [60, 842 - y], "size": 11})
                y += 20
            for r in range(5):
                yy = y + r * 18
                qty, price = rng.randint(1, 500), rng.randint(10, 99999) / 100
                for x, t in ((70, conv(f"項目 {r + 1}")), (300, str(qty)), (420, f"{price:,.2f}")):
                    items.append((pno, x, yy, t, 11))
                numbers.append({"page": pno, "text": f"{price:,.2f}"})
            items.append((pno, 60, y + 121, "https://example.org", 10))
        rot_text = conv("旋轉頁 12,345.67")
        numbers.append({"page": 3, "text": "12,345.67"})
        used = "".join(t for *_, t, _ in items) + rot_text
        fontfile = font
        if font.suffix.lower() == ".otf":
            fontfile = _subset(font, used, out / "native" / f".{label}-subset.otf")
        # 2. write the pages
        doc = pymupdf.open()
        for pno in range(3):
            page = doc.new_page(width=595, height=842)
            page.insert_font(fontname="F0", fontfile=str(fontfile))
            for ip, x, y, t, size in items:
                if ip == pno:
                    page.insert_text((x, y), t, fontname="F0", fontsize=size)
            top = 116 + 10 * 20
            for r in range(5):
                yy = top + r * 18
                page.draw_line((60, yy + 5), (535, yy + 5), color=(0.3, 0.3, 0.3), width=0.6)
            img = np.random.default_rng(pno).integers(0, 255, (64, 64, 3), np.uint8)
            _, png = cv2.imencode(".png", img)
            page.insert_image(pymupdf.Rect(420, 60, 500, 140), stream=png.tobytes())
            ly = top + 110
            page.insert_link({"kind": pymupdf.LINK_URI, "from": pymupdf.Rect(60, ly, 200, ly + 14),
                              "uri": "https://example.org/reglyph-test"})
            if pno:
                page.insert_link({"kind": pymupdf.LINK_GOTO, "from": pymupdf.Rect(220, ly, 300, ly + 14), "page": 0})
        rot = doc.new_page(width=595, height=842)
        rot.insert_font(fontname="F0", fontfile=str(fontfile))
        rot.insert_text((60, 100), rot_text, fontname="F0", fontsize=12)
        rot.set_rotation(90)
        doc.set_toc(toc)
        if font.suffix.lower() != ".otf":
            doc.subset_fonts()
        name = f"native/{label}.pdf"
        doc.save(str(out / name), garbage=3, deflate=True)
        if fontfile != font:
            fontfile.unlink()
        docs.append({"file": name, "font": font.name, "numbers": numbers, "lines": lines, "pages": 4,
                     "rotated_pages": [3]})
    return docs


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("out")
    ap.add_argument("--lines", type=int, default=30, help="lines per kind (each at 3 resolutions)")
    ap.add_argument("--seed", type=int, default=7)
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    rng = random.Random(a.seed)
    scans = gen_scans(out, a.lines, rng)
    native = gen_native(out, rng)
    (out / "index.json").write_text(json.dumps({"seed": a.seed, "scans": scans, "native": native},
                                               ensure_ascii=False, indent=1))
    print(f"{len(scans)} scan lines, {len(native)} native PDFs in {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
