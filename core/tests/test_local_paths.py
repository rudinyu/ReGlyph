"""Published files must not name the build machine's folders."""

import marshal
import sys
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
import check_local_paths  # noqa: E402
from check_local_paths import find  # noqa: E402

HOME = "/Users/someone"


def test_paths_are_found_in_files_and_zips(tmp_path):
    (tmp_path / "clean.txt").write_text("/home/else")
    assert find([str(tmp_path)], [HOME]) == []
    pyc = marshal.dumps(compile("x = 1", f"{HOME}/app/m.py", "exec"))
    with zipfile.ZipFile(tmp_path / "a.zip", "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("m.pyc", pyc)
    (tmp_path / "wide.bin").write_bytes(f"{HOME}/x".encode("utf-16-le"))
    assert sorted(Path(h).name for h in find([str(tmp_path)], [HOME])) == ["a.zip!m.pyc", "wide.bin"]


def test_build_service_accounts_are_not_looked_for(monkeypatch):
    # third-party wheels carry these: pydantic-core was built under /Users/runner
    monkeypatch.setattr(check_local_paths.os.path, "expanduser", lambda _: "/Users/runner")
    project = Path("/Users/runner/work/ReGlyph/ReGlyph")
    monkeypatch.setattr(check_local_paths, "ROOT", project)
    assert check_local_paths.private_folders() == [str(project)]  # str: backslashes on Windows
