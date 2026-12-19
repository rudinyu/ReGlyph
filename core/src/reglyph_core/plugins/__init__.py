"""Optional parts of the core, installed separately (ADR 0010).

A plugin adds one ability behind an interface the core knows, and everything
else works without it. It comes as one file, ``*.rgplugin``, the same for every
system, which the user installs (``Plugins.install``), turns off or removes.

A plugin is code that runs with the user's documents and rights. So only files
that are known are taken: ``known.json`` holds the SHA-256 of each plugin file
this version of ReGlyph works with, and the file is checked when it is installed
and again whenever it is loaded. Nothing is downloaded by ReGlyph.

A plugin brings its words in every language of the interface (``i18n/*.json``) and
a description of what it adds to it (``ui.json``). The app draws that with its own
controls, in the language chosen there.
"""

from __future__ import annotations

import hashlib
import importlib
import io
import json
import os
import re
import shutil
import sys
import threading
import zipfile
import zlib
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Protocol

SUFFIX = ".rgplugin"
MAX_FILE_BYTES = 256 << 20  # the layout plugin carries a 130 MB model
NAMES = ("formula", "layout")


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

    def draw(self, source: str, notation: str) -> Drawing:
        """``notation``: "simple" (as typed in a message), "math" (LaTeX) or "chem"
        (mhchem). Raises FormulaError."""

    def latex(self, source: str, notation: str) -> str:
        """The same formula as LaTeX."""

    def guess(self, text: str) -> tuple[str, str]:
        """A draft (source, notation) of a formula read by OCR."""


def _layout_built_in() -> bool:
    from ..ocr.models import model_dirs

    return any((d / "layout.json").is_file() for d in model_dirs())


def known_files() -> dict[str, dict[str, str]]:
    """Plugin name -> version -> SHA-256 of the file (written by tools/build_plugin.py)."""
    return json.loads((Path(__file__).parent / "known.json").read_text("utf-8"))


class PluginError(Exception):
    """A plugin cannot be installed or removed; the message says why."""


@dataclass(frozen=True)
class Package:
    """A plugin file whose contents are known."""

    name: str
    version: str
    sha256: str
    manifest: dict
    data: bytes

    @property
    def folder(self) -> str:
        return f"{self.name}-{self.sha256[:12]}"

    def interface(self) -> tuple[dict, dict]:
        """What it adds to the interface, and its words in each language."""
        with zipfile.ZipFile(io.BytesIO(self.data)) as z:
            languages = {PurePosixPath(n).stem: json.loads(z.read(n)) for n in z.namelist()
                         if n.startswith("i18n/") and n.endswith(".json")}
            return json.loads(z.read("ui.json")), languages


VERSION = re.compile(r"\d{1,4}(\.\d{1,4}){1,3}")


def newest(name: str) -> str:
    """The latest version of a plugin that this version of ReGlyph takes, or ""."""
    return max(known_files().get(name, {}), key=lambda v: [int(x) for x in v.split(".")], default="")


def read_package(path: Path) -> Package:
    """The plugin in a file, if it is one that this version of ReGlyph knows."""
    try:
        if path.stat().st_size > MAX_FILE_BYTES:
            raise PluginError("this file is not a ReGlyph plugin")
        data = path.read_bytes()
    except OSError as e:
        raise PluginError("the plugin file cannot be read") from e
    sha = hashlib.sha256(data).hexdigest()
    for name, versions in known_files().items():
        for version, known in versions.items():
            if name in NAMES and sha == known:
                with zipfile.ZipFile(io.BytesIO(data)) as z:
                    return Package(name, version, sha, json.loads(z.read("plugin.json")), data)
    # say what is wrong with it, without trusting anything in it
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            info = z.getinfo("plugin.json")
            found = json.loads(z.read(info)) if info.file_size < 65536 else {}
    except zipfile.BadZipFile:
        if not data.startswith(b"PK"):
            raise PluginError("this file is not a ReGlyph plugin") from None
        found = None  # a download cut short
    except (KeyError, ValueError, RuntimeError, NotImplementedError):
        raise PluginError("this file is not a ReGlyph plugin") from None
    if found is not None and not (isinstance(found, dict) and found.get("name") in NAMES):
        raise PluginError("this file is not a ReGlyph plugin")
    if found is not None and found.get("version") not in known_files().get(found["name"], {}):
        got, wanted = found.get("version"), newest(found["name"])
        if isinstance(got, str) and VERSION.fullmatch(got) and wanted:
            raise PluginError(f"this plugin is version {got}, but this version of ReGlyph takes version {wanted}: "
                              "take the one from the same download page as this version")
        raise PluginError("this plugin is made for another version of ReGlyph: take the one from the same download page as this version")
    raise PluginError("this plugin file was changed or damaged: download it again from the ReGlyph download page")


def _unpack(p: Package, folder: Path) -> Path:
    """The plugin's files on disk, exactly as packed; anything else found there is replaced."""
    home = folder / p.folder
    with zipfile.ZipFile(io.BytesIO(p.data)) as z:
        entries = [i for i in z.infolist() if not i.is_dir()]
        if any(PurePosixPath(i.filename).is_absolute() or ".." in PurePosixPath(i.filename).parts or "\\" in i.filename or ":" in i.filename
               for i in entries):
            raise PluginError("this file is not a ReGlyph plugin")

        def same(i) -> bool:
            f = home / i.filename
            try:
                return f.stat().st_size == i.file_size and zlib.crc32(f.read_bytes()) == i.CRC
            except OSError:
                return False

        if not all(same(i) for i in entries):
            fresh = folder / f".{p.folder}.{os.getpid()}.tmp"
            shutil.rmtree(fresh, ignore_errors=True)
            z.extractall(fresh)
            shutil.rmtree(home, ignore_errors=True)
            try:
                os.replace(fresh, home)
            except OSError:  # Windows: an old file there is still in use
                shutil.copytree(fresh, home, dirs_exist_ok=True)
                shutil.rmtree(fresh, ignore_errors=True)
    return home


@dataclass
class Plugins:
    """The plugins installed in ``folder``, and which of them are on."""

    folder: Path | None = None
    _loaded: dict[str, object] = field(default_factory=dict)
    _why: dict[str, str] = field(default_factory=dict)  # why one could not be loaded
    _paths: dict[str, str] = field(default_factory=dict)  # name -> its entry in sys.path
    _lock: threading.RLock = field(default_factory=threading.RLock)

    # ------------------------------------------------------------ on and off

    @property
    def _settings(self) -> Path | None:
        return self.folder / "settings.json" if self.folder else None

    def _off(self) -> set[str]:
        try:
            off = json.loads(self._settings.read_text("utf-8")).get("off", []) if self._settings else []
        except (OSError, ValueError, AttributeError):
            return set()  # no settings yet, or damaged ones: all on
        return {x for x in off if isinstance(x, str)} if isinstance(off, list) else set()

    def enabled(self, name: str) -> bool:
        return name in NAMES and name not in self._off()

    def set_enabled(self, name: str, on: bool) -> None:
        if name not in NAMES:
            raise KeyError(name)
        if self._settings is None:
            raise OSError("there is no place to keep the setting")
        with self._lock:
            off = self._off() - {name} if on else self._off() | {name}
            self.folder.mkdir(parents=True, exist_ok=True)
            tmp = self._settings.with_name("settings.json.tmp")
            tmp.write_text(json.dumps({"off": sorted(off)}), "utf-8")
            os.replace(tmp, self._settings)

    # ------------------------------------------------------------ installing

    def _file(self, name: str) -> Path | None:
        f = self.folder / f"{name}{SUFFIX}" if self.folder else None
        return f if f is not None and f.is_file() else None

    def installed(self, name: str) -> bool:
        return self._file(name) is not None

    def install(self, path: Path) -> str:
        """Take a plugin file; gives the plugin's name. Replaces the version installed before."""
        if self.folder is None:
            raise PluginError("there is no place to install plugins")
        with self._lock:
            p = read_package(Path(path))
            try:
                self.folder.mkdir(parents=True, exist_ok=True)
                tmp = self.folder / f".{p.name}.tmp"
                tmp.write_bytes(p.data)
                os.replace(tmp, self.folder / f"{p.name}{SUFFIX}")
                _unpack(p, self.folder)
            except OSError as e:
                raise PluginError("the plugin could not be written to its folder") from e
            self._forget(p.name)
            self._tidy(p.name, keep=p.folder)
            if not self.enabled(p.name):
                self.set_enabled(p.name, True)
            return p.name

    def remove(self, name: str) -> None:
        if name not in NAMES:
            raise KeyError(name)
        with self._lock:
            f = self._file(name)
            self._forget(name)
            try:
                if f is not None:
                    f.unlink()
            except OSError as e:
                raise PluginError("the plugin could not be removed: its file is in use") from e
            self._tidy(name)

    def _tidy(self, name: str, keep: str = "") -> None:
        for d in self.folder.glob(f"{name}-*") if self.folder else ():
            if d.is_dir() and d.name != keep:
                shutil.rmtree(d, ignore_errors=True)  # what is in use goes the next time

    def _forget(self, name: str) -> None:
        """Drop a loaded plugin, so that another version can be loaded in its place."""
        self._loaded.pop(name, None)
        self._why.pop(name, None)
        home = self._paths.pop(name, None)
        if home is None:
            return
        if home in sys.path:
            sys.path.remove(home)
        for mod, m in list(sys.modules.items()):
            if (getattr(m, "__file__", None) or "").startswith(home + os.sep):
                del sys.modules[mod]

    # ------------------------------------------------------------ use

    def get(self, name: str):
        """The plugin, or None when it is not installed, is off, or cannot be loaded."""
        if not self.enabled(name):
            return None
        with self._lock:
            f = self._file(name)
            if f is None:
                self._forget(name)
                return None
            if name not in self._loaded and name not in self._why:
                try:
                    p = read_package(f)
                    home = str(_unpack(p, self.folder))
                    # after everything else: a plugin cannot take the place of a module of the core
                    sys.path.append(home)
                    self._paths[name] = home
                    importlib.invalidate_caches()
                    self._loaded[name] = importlib.import_module(p.manifest["module"]).load()
                except PluginError as e:
                    self._why[name] = str(e)
                except Exception as e:  # noqa: BLE001  a broken plugin must not stop the core
                    self._why[name] = f"{type(e).__name__}: {e}"
            return self._loaded.get(name)

    def listing(self) -> list[dict]:
        out = []
        for name in NAMES:
            if name == "layout" and _layout_built_in():
                # the macOS app carries the model itself (ADR 0015): listed so that nobody looks for it
                out.append({"name": name, "built_in": True, "installed": False, "enabled": True, "available": True,
                            "version": "", "license": "Apache-2.0 (PP-DocLayout_plus-L)", "reason": "",
                            "latest": "", "file": "", "ui": None, "languages": {}})
                continue
            here = self._file(name)
            usable = self.get(name) is not None
            version = license = ""
            ui, languages = None, {}
            if here is not None:
                try:
                    p = read_package(here)
                    version, license = p.version, p.manifest.get("license", "")
                    ui, languages = p.interface()
                except PluginError as e:
                    self._why.setdefault(name, str(e))
            latest = newest(name)
            out.append({"name": name, "installed": here is not None, "enabled": self.enabled(name),
                        "available": usable or (here is not None and not self.enabled(name) and name not in self._why),
                        "version": version, "license": license, "reason": self._why.get(name, "") if here is not None else "",
                        "latest": latest, "file": f"ReGlyph-{name}-{latest}{SUFFIX}" if latest else "",
                        "ui": ui, "languages": languages})
        return out
