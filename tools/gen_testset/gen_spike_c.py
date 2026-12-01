"""Synthetic text-line images for Spike C (PP-OCRv5 Traditional / Simplified accuracy).

Each sample is one text line rendered with a known font at a size that
simulates 10.5 pt body text scanned at 300 / 200 / 150 dpi, optionally
degraded (blur, noise, JPEG, slight rotation) like a scan.

Traditional lines are built from word lists; the parallel Simplified line is
derived with OpenCC t2s (test-data generation only; the product never
converts scripts unless the user opts in). Fonts are read from the local
machine and nothing generated is committed.

Usage:
    uv run --project core python tools/gen_testset/gen_spike_c.py OUT_DIR [--lines 60]
"""

from __future__ import annotations

import argparse
import io
import json
import os
import random
from pathlib import Path

USER_FONTS = Path(os.environ.get("REGLYPH_TEST_FONT_DIR", Path.home() / "Library" / "Fonts"))
SYS_FONTS = Path("/System/Library/Fonts")

# (file, ttc index, label, style). Local fonts only; system fonts are never redistributed.
FONTS = {
    "zh-Hant": [
        (USER_FONTS / "SourceHanSansTC-Regular.otf", 0, "SourceHanSansTC", "黑體"),
        (USER_FONTS / "TW-Sung-98_1.ttf", 0, "TW-Sung", "宋體"),
        (USER_FONTS / "TW-Kai-98_1.ttf", 0, "TW-Kai", "楷體"),
        (SYS_FONTS / "STHeiti Light.ttc", 0, "Heiti TC", "黑體"),
    ],
    "zh-Hans": [
        (USER_FONTS / "SourceHanSansSC-Regular.otf", 0, "SourceHanSansSC", "黑體"),
        (SYS_FONTS / "Hiragino Sans GB.ttc", 0, "Hiragino Sans GB", "黑體"),
        (SYS_FONTS / "STHeiti Light.ttc", 1, "Heiti SC", "黑體"),
        (USER_FONTS / "TW-Sung-98_1.ttf", 0, "TW-Sung", "宋體"),
    ],
}

WORDS = (
    "報告 營業 收入 資料 處理 會議 記錄 說明 發票 號碼 銀行 帳戶 金額 總計 數量 單價 臺灣 臺北市 "
    "學校 圖書館 電話 電腦 網路 檔案 簽名 證明 申請 書 審核 機關 單位 負責人 聯絡 地址 縣市 鄉鎮 "
    "區 街 號 樓 統一 編號 營利 事業 登記 稅額 應付 實收 餘額 匯款 轉帳 憑證 傳票 會計 年度 "
    "預算 執行 進度 檢討 改善 決議 事項 附件 規格 型號 供應商 採購 契約 驗收 保固 維護 費用 "
    "總經理 董事長 員工 薪資 獎金 職務 部門 業務 開發 設計 測試 品質 關鍵 優化 專案 計畫 "
    "醫院 診所 藥局 處方 健保 掛號 門診 證書 執照 護照 戶籍 謄本 繳費 收據 價格 優惠 "
    "東西 這個 那裡 為了 從來 還是 已經 應該 認為 問題 經濟 發展 環境 歷史 文化 藝術 "
    "鐵路 車站 飛機 機場 輪船 運輸 郵局 郵遞區號 氣象 颱風 豐收 農業 漁業 礦業 電力 "
).split()
LATIN = "NT$ USD Invoice No. Total Tax ID Qty Unit Price PDF OCR A4 B2B ISO".split()


def make_line(rng: random.Random) -> str:
    parts: list[str] = []
    target = rng.randint(9, 18)
    while sum(len(p) for p in parts) < target:
        r = rng.random()
        if r < 0.72:
            parts.append(rng.choice(WORDS))
        elif r < 0.84:
            parts.append(rng.choice(["：", "，", "、", "（", "）", "「", "」", "；"]))
        elif r < 0.94:
            parts.append(rng.choice([f"{rng.randint(1, 99999):,}", f"{rng.randint(1, 9999)}.{rng.randint(0, 99):02d}",
                                     f"{rng.randint(1, 12)}月{rng.randint(1, 28)}日", f"{rng.randint(1, 100)}%"]))
        else:
            parts.append(" " + rng.choice(LATIN) + " ")
    return "".join(parts).strip()


DPIS = {"300dpi": 300, "200dpi": 200, "150dpi": 150}
PT = 10.5


def covers(font_path: Path, index: int, text: str) -> bool:
    from fontTools.ttLib import TTFont

    key = (str(font_path), index)
    if key not in _cmaps:
        _cmaps[key] = set(TTFont(str(font_path), fontNumber=index, lazy=True).getBestCmap())
    return all(ord(c) in _cmaps[key] or c == " " for c in text)


_cmaps: dict = {}


def render(text: str, font_path: Path, index: int, px: int, rng: random.Random, degrade: bool):
    import numpy as np
    from PIL import Image, ImageDraw, ImageFilter, ImageFont

    f = ImageFont.truetype(str(font_path), px, index=index)
    pad = max(4, px // 4)
    l, t, r, b = f.getbbox(text)
    w, h = r - l + 2 * pad, b - t + 2 * pad
    bg = 255 if not degrade else rng.randint(225, 250)
    fg = 0 if not degrade else rng.randint(10, 60)
    im = Image.new("L", (w, h), bg)
    ImageDraw.Draw(im).text((pad - l, pad - t), text, font=f, fill=fg)
    if degrade:
        im = im.rotate(rng.uniform(-0.8, 0.8), resample=Image.BICUBIC, expand=True, fillcolor=bg)
        im = im.filter(ImageFilter.GaussianBlur(rng.uniform(0.3, 0.9)))
        a = np.asarray(im, np.float32) + np.random.default_rng(rng.randint(0, 1 << 30)).normal(0, 6, im.size[::-1])
        im = Image.fromarray(a.clip(0, 255).astype("uint8"))
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=rng.randint(60, 85))
        im = Image.open(io.BytesIO(buf.getvalue())).convert("L")
    return im


def generate(out: Path, lines: int = 60, seed: int = 3) -> Path:
    import opencc

    t2s = opencc.OpenCC("t2s")
    rng = random.Random(seed)
    out.mkdir(parents=True, exist_ok=True)
    texts = [make_line(rng) for _ in range(lines)]
    samples = []
    n = 0
    for i, trad in enumerate(texts):
        simp = t2s.convert(trad)
        for script, text in (("zh-Hant", trad), ("zh-Hans", simp)):
            for fpath, fidx, flabel, style in FONTS[script]:
                if not fpath.exists() or not covers(fpath, fidx, text):
                    continue
                for dlabel, dpi in DPIS.items():
                    px = round(PT / 72 * dpi)
                    for degrade in (False, True):
                        name = f"{n:05d}.png"
                        render(text, fpath, fidx, px, rng, degrade).save(out / name)
                        samples.append({"file": name, "text": text, "script": script, "line": i,
                                        "font": flabel, "style": style, "dpi": dpi, "px": px,
                                        "degraded": degrade})
                        n += 1
    (out / "labels.json").write_text(json.dumps({"samples": samples, "pt": PT}, ensure_ascii=False, indent=0), "utf-8")
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("out", type=Path)
    ap.add_argument("--lines", type=int, default=60)
    a = ap.parse_args()
    print(generate(a.out, a.lines))


if __name__ == "__main__":
    main()
