"""Build script_tables.json and conversion.txt.gz (core/src/reglyph_core/text/) from OpenCC's data.

script_tables.json: characters that only Traditional writing uses, those that only Simplified
writing uses, and each one's counterpart. ReGlyph uses the table to *detect*
which script a document is written in and to flag OCR characters from the
other script; it never converts text with it (plan section 5).

conversion.txt.gz: the dictionaries of the conversion the user can ask for
(``text/conversion.py``), as they are. TSCharactersExt is left out: its
Simplified forms are in hardly any font.

    uv run --project core python tools/gen_script_tables/gen_script_tables.py

OpenCC (Apache-2.0) is a build-time dependency only; the generated files
carry its attribution.
"""

from __future__ import annotations

import gzip
import json
import subprocess
import tempfile
from pathlib import Path

import opencc

TEXT = Path(__file__).resolve().parents[2] / "core" / "src" / "reglyph_core" / "text"
OUT = TEXT / "script_tables.json"
CONVERSION = TEXT / "conversion.txt.gz"
CONVERSION_DICTS = ("CJK_Compatibility_Ideographs", "STPhrases", "STPhrases_GeneratedFromRegionalPhrases", "STCharacters",
                    "TSPhrases", "TSCharacters", "TWPhrases", "TWPhrasesRev", "TWVariants", "TWVariantsPhrases",
                    "TWVariantsRev", "TWVariantsRevPhrases")
CLIB = Path(opencc.__file__).parent / "clib"


def _entries(name: str) -> dict[str, list[str]]:
    """OpenCC dictionary as {word: [candidates...]} (exported with opencc_dict)."""
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / f"{name}.txt"
        subprocess.run([str(CLIB / "bin" / "opencc_dict"), "-i", str(CLIB / "share" / "opencc" / f"{name}.ocd2"),
                        "-o", str(out), "-f", "ocd2", "-t", "text"], check=True)
        table = {}
        for line in out.read_text("utf-8").splitlines():
            key, _, vals = line.partition("\t")
            table[key] = vals.split(" ")
        return table


def _dictionary(name: str) -> dict[str, list[str]]:
    return {k: v for k, v in _entries(name).items() if len(k) == 1}


def write_conversion() -> None:
    lines = [f"# OpenCC {opencc.__version__} dictionaries (https://github.com/BYVoid/OpenCC), Apache-2.0; first candidate only"]
    for name in CONVERSION_DICTS:
        lines.append(f"@{name}")
        lines += [f"{k}\t{v[0]}" for k, v in sorted(_entries(name).items())]
    CONVERSION.write_bytes(gzip.compress(("\n".join(lines) + "\n").encode("utf-8"), 9, mtime=0))
    print(f"{CONVERSION}: {len(lines)} lines, {CONVERSION.stat().st_size} bytes")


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
    write_conversion()


if __name__ == "__main__":
    main()
