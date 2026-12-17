"""Optional parts of the core (ADR 0010).

A plugin adds one ability behind an interface the rest of the core knows, and
everything else works without it: it can be turned off, be left out of a build,
or be replaced by another that keeps to the interface. Plugins come with ReGlyph.
Code from elsewhere is not loaded: it would run with the user's documents and
rights.

``get(name)`` gives the plugin, or None when it is off or cannot be loaded;
``listing()`` says which and why.
"""

from __future__ import annotations

import importlib
import json
import os
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol


@dataclass(frozen=True)
class Drawing:
    """Vector shapes of one line: font size 1, baseline at y = 0, y up, from x = 0."""

    paths: tuple[tuple[tuple[str, tuple[float, ...]], ...], ...]  # filled paths of ("m"|"l"|"c"|"h", coordinates)
    width: float
    ascent: float
    descent: float  # below the baseline, positive
    text: str  # as plain text, for searching and copying


class FormulaError(Exception):
    """The formula cannot be drawn; the message says what is wrong with it."""


class FormulaPlugin(Protocol):
    """Typesets formulas of mathematics, physics and chemistry."""

    version: str
    license: str

    def draw(self, source: str, notation: str) -> Drawing:
        """``notation``: "simple" (as typed in a message), "math" (LaTeX) or "chem"
        (mhchem). Raises FormulaError."""

    def latex(self, source: str, notation: str) -> str:
        """The same formula as LaTeX."""

    def guess(self, text: str) -> tuple[str, str]:
        """A draft (source, notation) of a formula read by OCR."""


MODULES = {"formula": "reglyph_core.plugins.formula"}  # name -> module with ``load()``


@dataclass
class Plugins:
    """The plugins and which of them are on, remembered in ``settings``."""

    settings: Path | None = None
    _loaded: dict[str, object] = field(default_factory=dict)
    _why: dict[str, str] = field(default_factory=dict)  # why one could not be loaded
    _lock: threading.RLock = field(default_factory=threading.RLock)

    def _off(self) -> set[str]:
        try:
            off = json.loads(self.settings.read_text("utf-8")).get("off", []) if self.settings else []
        except (OSError, ValueError, AttributeError):
            return set()  # no settings yet, or damaged ones: all on
        return {x for x in off if isinstance(x, str)} if isinstance(off, list) else set()

    def enabled(self, name: str) -> bool:
        return name in MODULES and name not in self._off()

    def set_enabled(self, name: str, on: bool) -> None:
        if name not in MODULES:
            raise KeyError(name)
        if self.settings is None:
            raise OSError("there is no place to keep the setting")
        with self._lock:
            off = self._off() - {name} if on else self._off() | {name}
            self.settings.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.settings.with_name(self.settings.name + ".tmp")
            tmp.write_text(json.dumps({"off": sorted(off)}), "utf-8")
            os.replace(tmp, self.settings)

    def get(self, name: str):
        if not self.enabled(name):
            return None
        with self._lock:
            if name not in self._loaded and name not in self._why:
                try:
                    self._loaded[name] = importlib.import_module(MODULES[name]).load()
                except Exception as e:  # noqa: BLE001  a part left out or broken must not stop the core
                    self._why[name] = f"{type(e).__name__}: {e}"
            return self._loaded.get(name)

    def listing(self) -> list[dict]:
        out = []
        for name in MODULES:
            on = self.enabled(name)
            p = self.get(name)
            out.append({"name": name, "enabled": on, "available": p is not None if on else name not in self._why,
                        "version": getattr(p, "version", ""), "license": getattr(p, "license", ""),
                        "reason": self._why.get(name, "")})
        return out
