"""Release tooling (phase 9): license policy, update manifest, version sync."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

TOOLS = Path(__file__).resolve().parents[2] / "tools"
sys.path.insert(0, str(TOOLS))

import license_audit  # noqa: E402
import updater_manifest  # noqa: E402
import version  # noqa: E402


@pytest.mark.parametrize("expr,ok", [
    ("MIT", True), ("MIT OR Apache-2.0", True), ("MIT/Apache-2.0", True),
    ("(MIT OR Apache-2.0) AND Unicode-3.0", True), ("Apache-2.0 WITH LLVM-exception", True),
    ("GPL-2.0-or-later WITH Bootloader-exception", True), ("AGPL-3.0-only", True),
    ("GPL-2.0-only", False), ("GPL-2.0-only OR MIT", True), ("GPL-2.0-only AND MIT", False),
    ("SSPL-1.0", False), ("CC-BY-NC-4.0", False), ("Apache-2.0 WITH Made-Up", False), ("", False), ("(MIT", False),
])
def test_license_policy_follows_the_agpl_compatibility_table(expr, ok):
    assert license_audit.spdx_ok(expr) is ok


def test_audit_needs_a_reason_to_accept_unknown_licenses():
    comps = [{"ecosystem": "pypi", "name": "a", "version": "1", "license": ""},
             {"ecosystem": "pypi", "name": "b", "version": "1", "license": ""},
             {"ecosystem": "cargo", "name": "c", "version": "1", "license": "GPL-2.0-only"}]
    problems = license_audit.audit(comps, {"pypi/b": {"license": "NOASSERTION", "accept": "empty package"}})
    assert problems == ["pypi/a 1: no license metadata", "cargo/c 1: GPL-2.0-only"]


def test_update_manifest_merges_platforms_of_one_version():
    m = updater_manifest.add({}, "0.2.0", "darwin-aarch64", "ReGlyph-0.2.0-macos-arm64.app.tar.gz", "SIG1\n", "o/r")
    m = updater_manifest.add(m, "0.2.0", "windows-x86_64", "ReGlyph-0.2.0-windows-x64-setup.exe", "SIG2", "o/r")
    assert m["version"] == "0.2.0" and set(m["platforms"]) == {"darwin-aarch64", "windows-x86_64"}
    assert m["platforms"]["darwin-aarch64"] == {
        "signature": "SIG1", "url": "https://github.com/o/r/releases/download/v0.2.0/ReGlyph-0.2.0-macos-arm64.app.tar.gz"}
    with pytest.raises(ValueError):
        updater_manifest.add(m, "0.3.0", "darwin-x86_64", "x", "s", "o/r")  # one manifest per version


def test_every_component_has_the_same_version():
    found = version.read()
    assert None not in found.values() and len(set(found.values())) == 1, found
