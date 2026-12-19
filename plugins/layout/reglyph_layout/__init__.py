"""Layout plugin (ADR 0015): the PP-DocLayout_plus-L layout model for Windows.

The macOS app carries the model itself. On Windows it is this separate download,
so the zip stays small and older computers are not slowed by it unasked. When a
scanned page is rebuilt and split into objects, the model tells which parts of the
picture are photos, charts and seals, so that each stays one object. The plugin
holds only the model and its settings; the core runs it with ONNX Runtime, offline.
"""

from __future__ import annotations

from pathlib import Path


class LayoutPlugin:
    model_dir = Path(__file__).resolve().parent


def load() -> LayoutPlugin:
    return LayoutPlugin()
