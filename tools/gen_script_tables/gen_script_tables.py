"""Build core/src/reglyph_core/text/script_tables.json from OpenCC's character data.

Characters that only Traditional writing uses, those that only Simplified
writing uses, and each one's counterpart. ReGlyph uses the table to *detect*
which script a document is written in and to flag OCR characters from the
other script; it never converts text with it (plan section 5).

    uv run --project core python tools/gen_script_tables/gen_script_tables.py

OpenCC (Apache-2.0) is a build-time dependency only; the generated table
carries its attribution.
"""

from __future__ import annotations

import json
import subprocess
import tempfile
from pathlib import Path

import opencc

OUT = Path(__file__).resolve().parents[2] / "core" / "src" / "reglyph_core" / "text" / "script_tables.json"
CLIB = Path(opencc.__file__).parent / "clib"


def _dictionary(name: str) -> dict[str, list[str]]:
    """OpenCC character dictionary as {char: [candidates...]} (exported with opencc_dict)."""
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / f"{name}.txt"
        subprocess.run([str(CLIB / "bin" / "opencc_dict"), "-i", str(CLIB / "share" / "opencc" / f"{name}.ocd2"),
                        "-o", str(out), "-f", "ocd2", "-t", "text"], check=True)
        table = {}
        for line in out.read_text("utf-8").splitlines():
            key, _, vals = line.partition("\t")
            if len(key) == 1:
                table[key] = vals.split(" ")
        return table


def main() -> None:
    ts = _dictionary("TSCharacters")  # Traditional -> Simplified candidates
    st = _dictionary("STCharacters")  # Simplified -> Traditional candidates
    # A character that is among its own candidates is written that way in both
    # scripts (后 in 皇后, 乾 in 乾坤): it says nothing about the script.
    hant = {c: v for c, v in ts.items() if c not in v}
    hans = {c: v for c, v in st.items() if c not in v}
    data = {
        "source": "OpenCC TSCharacters/STCharacters (Apache-2.0); characters valid in both scripts removed",
        "hant_only": dict(sorted(hant.items())),
        "hans_only": dict(sorted(hans.items())),
    }
    OUT.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), "utf-8")
    print(f"{OUT}: {len(hant)} Traditional-only, {len(hans)} Simplified-only characters")


if __name__ == "__main__":
    main()
