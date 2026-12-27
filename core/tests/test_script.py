"""Script detection and cross-script flagging (plan section 5)."""

from reglyph_core.text.script import SELDOM_HANT, char_script, counterparts, detect, other_script_chars, suspect_chars


def test_script_specific_and_neutral_characters():
    assert char_script("營") == "zh-Hant" and char_script("营") == "zh-Hans"
    assert char_script("戶") == "zh-Hant" and char_script("户") == "zh-Hans"
    assert char_script("謄") == "zh-Hant" and counterparts("謄") == ["誊"]
    # valid in both scripts: never evidence, never flagged
    for c in "后干台里面乾的人A1，":
        assert char_script(c) == "und", c
    assert counterparts("营") == ["營"]


def test_detect_needs_evidence_and_dominance():
    assert detect(["臺灣營業收入報告"]) == "zh-Hant"
    assert detect(["台湾营业收入报告"]) == "zh-Hans"
    assert detect(["人口 123"]) == "und"          # no script-specific characters
    assert detect(["營業", "营业收入报告单"]) == "und"  # mixed: do not guess


def test_flags_only_the_other_script():
    assert other_script_chars("營业收入", "zh-Hant") == [1]   # 业 is Simplified
    assert other_script_chars("营業收入", "zh-Hans") == [1]   # 業 is Traditional
    assert other_script_chars("皇后與王后", "zh-Hant") == []  # 后 is valid in Traditional
    assert other_script_chars("营业", "und") == []


def test_mixed_line_is_flagged_even_without_a_document_script():
    # one short line: too little evidence for a document script, but 統 read as 统 must not pass silently
    assert detect(["统一收據 Price"]) == "und"
    assert suspect_chars("统一收據 Price", "und") == [0, 3]        # tie: flag both kinds
    assert suspect_chars("统一收據報告", "und") == [0]             # minority (Simplified) only
    assert suspect_chars("统一收据", "und") == []                  # consistent line: nothing to flag
    assert suspect_chars("營业收入", "zh-Hant") == other_script_chars("營业收入", "zh-Hant")


def test_what_traditional_text_hardly_has_is_flagged_there_only():
    assert other_script_chars("適合售价", "zh-Hant") == [3] and counterparts("价") == ["價"]
    assert other_script_chars("手頭拮据，數据", "zh-Hant") == [6]  # 拮据 is Traditional
    assert other_script_chars("售价适合", "zh-Hans") == []
    assert suspect_chars("請款3万元", "und") == []  # Japanese or not known: as before
    assert char_script("价") == "und" and detect(["价适确种据"]) == "und"  # never evidence


def test_what_traditional_text_hardly_has_is_rare_in_big5():
    def common(c):
        try:
            return 0xA440 <= int.from_bytes(c.encode("big5"), "big") <= 0xC67E
        except UnicodeEncodeError:
            return False

    for c, other in SELDOM_HANT.items():
        assert not common(c) and common(other) and char_script(c) == "und", c
    assert not set("筱璇涂淀厘膻后里台面余范") & set(SELDOM_HANT)
