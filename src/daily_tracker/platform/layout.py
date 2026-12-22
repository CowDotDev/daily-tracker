"""Where installed versions live, and the stable paths in front of them (plan §16.5).

    <data>/versions/<version>/core/   dt, in its own uv tool environment
    <data>/versions/<version>/app/    the app
    <data>/install.json               which version is in use, and the ones before

`dt` and the app are reached through paths that never change: symlinks on Linux
and macOS, and on Windows a small stub that reads `current.txt`. Switching
versions rewrites only those, so a running version is never half-replaced, and
going back needs no download.

The Linux layout has run; the macOS and Windows ones have not.
"""

from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

import platformdirs

from ..errors import DtError
from . import paths

NAME = "daily-tracker"
APP_BINARY = "daily-tracker-app"
MAC_BUNDLE = f"{NAME}.app"
# In the Windows app archive; copied once into the stable folder.
WINDOWS_STUBS = {"launcher.exe": ("dt.exe",), "launcher-w.exe": (f"{NAME}.exe", "dtw.exe")}


def windows() -> bool:
    return sys.platform == "win32"


def mac() -> bool:
    return sys.platform == "darwin"


def data_root() -> Path:
    chosen = os.environ.get("DT_DATA_DIR")
    return paths.guard(Path(chosen or platformdirs.user_data_dir(NAME, appauthor=False)))


def versions_dir() -> Path:
    return data_root() / "versions"


def version_dir(version: str) -> Path:
    if not version or version in (".", "..") or any(c in version for c in "/\\:"):
        raise DtError("bad_version", f"not a version: {version!r}")
    return versions_dir() / version


def bin_dir() -> Path:
    """The folder of the stable paths."""
    if windows():
        local = os.environ.get("LOCALAPPDATA") or Path.home() / "AppData/Local"
        return paths.guard(Path(local) / "Programs" / NAME)
    chosen = os.environ.get("XDG_BIN_HOME")
    return paths.guard(Path(chosen) if chosen else Path.home() / ".local/bin")


def _exe(name: str) -> str:
    return f"{name}.exe" if windows() else name


def stable_dt() -> Path:
    return bin_dir() / _exe("dt")


def stable_app() -> Path:
    """What starts the app, whichever version is in use."""
    if windows():
        return bin_dir() / f"{NAME}.exe"
    if mac():
        return paths.guard(Path.home() / "Applications" / MAC_BUNDLE)
    return bin_dir() / APP_BINARY


def stable_app_binary() -> Path:
    return stable_app() / "Contents/MacOS" / APP_BINARY if mac() else stable_app()


def core_dt(folder: Path) -> Path:
    return folder / "core" / "bin" / _exe("dt")


def app_path(folder: Path) -> Path:
    """What the stable app path points at, inside a version folder."""
    return folder / "app" / (MAC_BUNDLE if mac() else _exe(APP_BINARY))


def app_binary(folder: Path) -> Path:
    path = app_path(folder)
    return path / "Contents/MacOS" / APP_BINARY if mac() else path


def managed() -> bool:
    """Whether this dt runs from a version folder."""
    try:
        return Path(sys.prefix).resolve().is_relative_to(versions_dir().resolve())
    except (DtError, OSError):
        return False


def find_uv() -> str:
    found = shutil.which("uv")
    if found:
        return found
    # The app is started by the desktop, whose PATH may not have your shell's.
    for folder in (bin_dir(), Path.home() / ".local/bin", Path.home() / ".cargo/bin"):
        candidate = folder / _exe("uv")
        if candidate.is_file():
            return str(candidate)
    raise DtError("no_uv", "uv is not installed; see https://docs.astral.sh/uv/")


# --- switching ---------------------------------------------------------------


def _ours(link: Path) -> bool:
    """A symlink that an install of ours made, even if its target is gone."""
    target = Path(os.readlink(link))
    target = target if target.is_absolute() else link.parent / target
    text = os.path.normpath(target)
    if Path(text).is_relative_to(os.path.normpath(data_root())):
        return True
    # A plain `uv tool install daily-tracker`, which this replaces.
    return f"{os.sep}tools{os.sep}{NAME}{os.sep}" in text


def check_replaceable(link: Path) -> None:
    """Refuse to take over a path that something else put there."""
    if windows():
        return
    if link.is_symlink():
        if not _ours(link):
            raise DtError("in_the_way", f"{link} points somewhere else; move it first")
    elif link.exists() and not (mac() and link.name == MAC_BUNDLE and _our_bundle(link)):
        raise DtError("in_the_way", f"{link} exists and is not ours; move it first")


def _our_bundle(bundle: Path) -> bool:
    import plistlib

    try:
        info = plistlib.loads((bundle / "Contents/Info.plist").read_bytes())
    except (OSError, ValueError):
        return False
    return str(info.get("CFBundleExecutable")) == APP_BINARY


def _symlink(link: Path, target: Path) -> None:
    check_replaceable(link)
    link.parent.mkdir(parents=True, exist_ok=True)
    if link.is_dir() and not link.is_symlink():  # a bundle copied there by `dt app install`
        old = link.with_name(f"{link.name}.old")
        shutil.rmtree(old, ignore_errors=True)
        os.replace(link, old)
    temporary = link.with_name(f".{link.name}.new")
    temporary.unlink(missing_ok=True)
    temporary.symlink_to(target)
    os.replace(temporary, link)


def switch(folder: Path, *, core: bool = True, app: bool = True) -> None:
    """Point the stable paths at the version in `folder`."""
    paths.guard(folder)
    if windows():
        _switch_windows(folder)
        return
    wanted = []
    if core:
        wanted.append((stable_dt(), core_dt(folder)))
    if app:
        wanted.append((stable_app(), app_path(folder)))
    for link, target in wanted:  # check both before changing either
        if not target.exists():
            raise DtError("incomplete", f"{target} is missing")
        check_replaceable(link)
    for link, target in wanted:
        _symlink(link, target)


def _switch_windows(folder: Path) -> None:
    stable = bin_dir()
    stable.mkdir(parents=True, exist_ok=True)
    for stub, names in WINDOWS_STUBS.items():
        source = folder / "app" / stub
        for name in names:
            # A running stub cannot be overwritten, and never needs to be.
            if not (stable / name).exists() and source.is_file():
                shutil.copyfile(source, stable / name)
    temporary = stable / ".current.txt.new"
    temporary.write_text(str(folder), encoding="utf-8")
    os.replace(temporary, stable / "current.txt")
