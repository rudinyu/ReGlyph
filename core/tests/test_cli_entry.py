"""The packaged core runs the command line for every subcommand of
reglyph_core.cli, and is the app's JSON-RPC sidecar otherwise
(packaging/reglyph_core_main.py on macOS, packaging/windows_cross/sitecustomize.py
on Windows: that one is run by test_windows_startup through smoke_sidecar)."""

import json
import subprocess
import sys
from pathlib import Path

import pymupdf
import pytest

from reglyph_core import cli

REPO = Path(__file__).resolve().parents[2]
MAIN = REPO / "packaging" / "reglyph_core_main.py"


def test_the_command_list_is_the_parsers():
    sub = next(a for a in cli.parser()._actions if a.dest == "cmd")
    assert set(sub.choices) == set(cli.COMMANDS)


@pytest.fixture
def boxed(tmp_path):
    path = tmp_path / "boxed.pdf"
    d = pymupdf.open()
    p = d.new_page()
    p.insert_text((80, 120), "Amount 12,500 due", fontname="helv", fontsize=20)
    p.draw_rect(pymupdf.Rect(70, 100, 300, 128), color=None, fill=(1, 1, 1))
    d.save(path)
    return path


def run_main(*args):
    return subprocess.run([sys.executable, str(MAIN), *args], capture_output=True, text=True, timeout=120,
                          stdin=subprocess.DEVNULL)


@pytest.mark.parametrize("cmd", cli.COMMANDS)
def test_the_packaged_entry_runs_every_command(cmd, boxed, tmp_path):
    args = {"find": [str(boxed), "12,500"], "edit": [str(boxed), "--find", "12,500", "--replace", "13,500",
                                                    "-o", str(tmp_path / "e.pdf"), "--dry-run", "--no-font-index"],
            "compare": [str(boxed), str(boxed)], "info": [str(boxed)], "covers": [str(boxed), "--json"],
            "send-behind": [str(boxed), "--all", "-o", str(tmp_path / "s.pdf")]}[cmd]
    r = run_main(cmd, *args)
    assert "core.ready" not in r.stdout, f"{cmd} started the sidecar"
    assert r.returncode in (0, 2), r.stderr
    if cmd == "covers":
        assert [c["kind"] for c in json.loads(r.stdout)] == ["shape"]


def test_without_a_command_the_entry_is_the_sidecar():
    r = run_main()
    assert '"core.ready"' in r.stdout and r.returncode == 0
