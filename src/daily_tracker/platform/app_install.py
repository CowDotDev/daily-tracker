"""`dt app install`: put the app where each OS expects it (plan §12.5).

The binary goes in a versioned folder behind a stable launcher (`layout.py`), so a
later update never needs an uninstall (§16.5). Every path written is checked against
the test guard.

The Linux layout has run; the macOS and Windows ones have not.
"""

from __future__ import annotations

import os
import plistlib
import shutil
import subprocess
import sys
from pathlib import Path

from .. import versions
from ..errors import DtError
from . import layout, paths

APP_ID = "dev.dailytracker.app"  # the same ID the app registers
NAME = "daily-tracker"
BINARY = "daily-tracker-app"
_RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"


def version() -> str:
    return versions.current()


def dt_command() -> Path:
    """The `dt` the app is told to call: the stable path, or the one beside this Python."""
    if layout.managed():
        return layout.stable_dt()  # a version folder is pruned in the end
    beside = Path(sys.executable).with_name("dt.exe" if sys.platform == "win32" else "dt")
    found = beside if beside.is_file() else shutil.which("dt")
    if not found:
        raise DtError("no_dt", "cannot find the dt command to give the app")
    return Path(found).absolute()


def _home() -> Path:
    return Path.home()


def _xdg(variable: str, fallback: str) -> Path:
    value = os.environ.get(variable)
    return Path(value) if value else _home() / fallback


def build() -> Path:
    """A release build of this checkout. The `tooling` feature stays off."""
    checkout = Path(__file__).resolve().parents[3]
    if not (checkout / "app" / "Cargo.toml").is_file():
        raise DtError("no_checkout", "there is no app source here; pass --binary")
    cargo = shutil.which("cargo")
    if not cargo:
        raise DtError("no_cargo", "cargo is not on PATH; install Rust, or pass --binary")
    command = [cargo, "build", "--release", "--locked", "-p", BINARY]
    if subprocess.run(command, cwd=checkout, stdout=sys.stderr).returncode:
        raise DtError("build_failed", "cargo could not build the app; see the messages above")
    target = Path(os.environ.get("CARGO_TARGET_DIR") or checkout / "target")
    name = f"{BINARY}.exe" if sys.platform == "win32" else BINARY
    built = (target if target.is_absolute() else checkout / target) / "release" / name
    if not built.is_file():
        raise DtError("build_failed", f"the build did not produce {built}")
    return built


def _write(path: Path, data: bytes, files: list[str], mode: int = 0o644) -> None:
    paths.guard(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.new")
    temporary.write_bytes(data)
    temporary.chmod(mode)
    try:
        os.replace(temporary, path)
    except PermissionError:  # Windows keeps a running program locked, but lets it be renamed
        old = path.with_name(f"{path.name}.old")
        old.unlink(missing_ok=True)
        os.replace(path, old)
        os.replace(temporary, path)
    files.append(str(path))


# --- Linux ----------------------------------------------------------------------


def _quoted(argument: str) -> str:
    """One argument of a desktop entry's Exec line."""
    for character in ("\\", '"', "`", "$"):
        argument = argument.replace(character, "\\" + character)
    # The whole value is unescaped once more before Exec is parsed.
    return '"' + argument.replace("\\", "\\\\").replace("%", "%%") + '"'


def desktop_entry(launcher: Path, dt: Path, *, autostart: bool) -> str:
    lines = [
        "[Desktop Entry]",
        "Type=Application",
        f"Name={NAME}",
        "Comment=Quick notes and check-ins",
        f"Exec={_quoted(str(launcher))} --dt {_quoted(str(dt))}",
        "Terminal=false",
        "Categories=Utility;",
        f"StartupWMClass={APP_ID}",
    ]
    if autostart:
        lines.append("X-GNOME-Autostart-enabled=true")
    return "\n".join(lines) + "\n"


def _linux_places() -> dict[str, Path]:
    data = _xdg("XDG_DATA_HOME", ".local/share")
    return {
        "launcher": _xdg("XDG_BIN_HOME", ".local/bin") / BINARY,
        "entry": data / "applications" / f"{APP_ID}.desktop",
        "autostart": _xdg("XDG_CONFIG_HOME", ".config") / "autostart" / f"{APP_ID}.desktop",
    }


def _link(launcher: Path, target: Path, files: list[str]) -> None:
    paths.guard(launcher.parent)
    launcher.parent.mkdir(parents=True, exist_ok=True)
    if launcher.exists() and not launcher.is_symlink():
        raise DtError("in_the_way", f"{launcher} exists and is not ours; move it first")
    temporary = launcher.with_name(f".{launcher.name}.new")
    temporary.unlink(missing_ok=True)
    temporary.symlink_to(target)
    os.replace(temporary, launcher)
    files.append(str(launcher))


def _linux_autostart(dt: Path, login: bool, files: list[str]) -> None:
    places = _linux_places()
    if login:
        _write(places["autostart"],
               desktop_entry(places["launcher"], dt, autostart=True).encode(), files)
    else:
        paths.guard(places["autostart"].parent)
        places["autostart"].unlink(missing_ok=True)


def _install_linux(binary: bytes, dt: Path, login: bool, files: list[str]) -> Path:
    places = _linux_places()
    app = layout.app_binary(layout.version_dir(version()))
    _write(app, binary, files, 0o755)
    _link(places["launcher"], app, files)
    _write(places["entry"],
           desktop_entry(places["launcher"], dt, autostart=False).encode(), files)
    _linux_autostart(dt, login, files)
    return places["launcher"]


# --- macOS ------------------------------------------------------------------------


def _mac_places() -> dict[str, Path]:
    return {
        "bundle": _home() / "Applications" / f"{NAME}.app",
        "agent": _home() / "Library/LaunchAgents" / f"{APP_ID}.plist",
    }


def _install_macos(binary: bytes, dt: Path, login: bool, files: list[str],
                   warnings: list[str]) -> Path:
    places = _mac_places()
    contents = places["bundle"] / "Contents"
    app = contents / "MacOS" / BINARY
    _write(app, binary, files, 0o755)
    _write(contents / "Info.plist", plistlib.dumps({
        "CFBundleIdentifier": APP_ID, "CFBundleName": NAME, "CFBundleExecutable": BINARY,
        "CFBundlePackageType": "APPL", "CFBundleShortVersionString": version(),
        "LSUIElement": True,  # a menu bar app: no Dock icon
        "LSEnvironment": {"DT_BIN": str(dt)},
    }), files)
    signed = subprocess.run(["codesign", "-s", "-", "--force", "--deep", str(places["bundle"])],
                            capture_output=True, text=True)
    if signed.returncode:
        warnings.append(f"could not sign the app: {signed.stderr.strip()}")
    _mac_agent(dt, login, files)
    return places["bundle"]


def _mac_agent(dt: Path, login: bool, files: list[str]) -> None:
    places = _mac_places()
    app = places["bundle"] / "Contents" / "MacOS" / BINARY
    if login:
        _write(places["agent"], plistlib.dumps({
            "Label": APP_ID, "ProgramArguments": [str(app), "--dt", str(dt)],
            "RunAtLoad": True, "ProcessType": "Interactive",
        }), files)
    else:
        paths.guard(places["agent"].parent)
        places["agent"].unlink(missing_ok=True)


# --- Windows ------------------------------------------------------------------------


def _windows_places() -> dict[str, Path]:
    local = Path(os.environ.get("LOCALAPPDATA") or _home() / "AppData/Local")
    roaming = Path(os.environ.get("APPDATA") or _home() / "AppData/Roaming")
    return {
        "folder": local / "Programs" / NAME,
        "shortcut": roaming / "Microsoft/Windows/Start Menu/Programs" / f"{NAME}.lnk",
    }


def _install_windows(binary: bytes, dt: Path, login: bool, files: list[str],
                     warnings: list[str]) -> Path:
    places = _windows_places()
    app = places["folder"] / f"{NAME}.exe"
    _write(app, binary, files)
    _windows_shortcut(app, dt, files, warnings)
    _windows_login(f'"{app}" --dt "{dt}"' if login else None)
    return app


def _windows_shortcut(app: Path, dt: Path, files: list[str], warnings: list[str]) -> None:
    places = _windows_places()
    paths.guard(places["shortcut"])
    script = ("$s = (New-Object -ComObject WScript.Shell).CreateShortcut($env:DT_LINK); "
              "$s.TargetPath = $env:DT_APP; $s.Arguments = $env:DT_ARGS; $s.Save()")
    made = subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
        env=os.environ | {"DT_LINK": str(places["shortcut"]), "DT_APP": str(app),
                          "DT_ARGS": f'--dt "{dt}"'},
        capture_output=True, text=True)
    if made.returncode:
        warnings.append(f"no Start Menu shortcut: {made.stderr.strip()}")
    else:
        files.append(str(places["shortcut"]))


def _windows_login(command: str | None) -> None:
    import winreg

    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
        if command:
            winreg.SetValueEx(key, NAME, 0, winreg.REG_SZ, command)
        else:
            try:
                winreg.DeleteValue(key, NAME)
            except FileNotFoundError:
                pass


# --- both directions -----------------------------------------------------------------


def install(*, binary: Path | None = None, login: bool = True) -> dict:
    source = binary.expanduser() if binary else build()
    if not source.is_file():
        raise DtError("no_file", f"{source} is not a file")
    data, dt = source.read_bytes(), dt_command()
    files: list[str] = []
    warnings: list[str] = []
    if sys.platform == "win32":
        app = _install_windows(data, dt, login, files, warnings)
    elif sys.platform == "darwin":
        app = _install_macos(data, dt, login, files, warnings)
    else:
        app = _install_linux(data, dt, login, files)
    return {"version": version(), "app": str(app), "files": files, "warnings": warnings}


def set_login(enabled: bool) -> bool:
    """Start at sign-in, or not. False if the app is not installed here."""
    files: list[str] = []
    if sys.platform == "win32":
        app = _windows_places()["folder"] / f"{NAME}.exe"
        if not app.is_file():
            return False
        paths.guard(app)
        _windows_login(f'"{app}" --dt "{dt_command()}"' if enabled else None)
    elif sys.platform == "darwin":
        if not _mac_places()["bundle"].is_dir():
            return False
        _mac_agent(dt_command(), enabled, files)
    else:
        if not _linux_places()["launcher"].is_symlink():
            return False
        _linux_autostart(dt_command(), enabled, files)
    return True


def uninstall() -> dict:
    removed: list[str] = []

    def remove(path: Path) -> None:
        paths.guard(path.parent)
        if path.is_dir() and not path.is_symlink():
            shutil.rmtree(path)
        elif path.exists() or path.is_symlink():
            path.unlink()
        else:
            return
        removed.append(str(path))

    if sys.platform == "win32":
        places = _windows_places()
        _windows_login(None)
        remove(places["shortcut"])
        remove(places["folder"])
    elif sys.platform == "darwin":
        places = _mac_places()
        remove(places["agent"])
        remove(places["bundle"])
    else:
        places = _linux_places()
        remove(places["autostart"])
        remove(places["entry"])
        if places["launcher"].is_symlink():
            remove(places["launcher"])
        remove(layout.data_root() / "app")  # where an earlier `dt app install` put it
    if layout.versions_dir().is_dir():
        for folder in layout.versions_dir().iterdir():
            remove(folder / "app")  # dt itself stays
    return {"removed": removed}


# --- what the updater needs -------------------------------------------------------


def register(dt: Path, *, login: bool) -> list[str]:
    """Desktop, Start Menu and sign-in entries for the app at its stable path."""
    files: list[str] = []
    if sys.platform == "win32":
        places = _windows_places()
        app = layout.stable_app()
        _windows_shortcut(app, dt, files, [])
        _windows_login(f'"{app}" --dt "{dt}"' if login else None)
    elif sys.platform == "darwin":
        _mac_agent(dt, login, files)
    else:
        places = _linux_places()
        _write(places["entry"],
               desktop_entry(places["launcher"], dt, autostart=False).encode(), files)
        _linux_autostart(dt, login, files)
    return files


def refresh_entries() -> None:
    """Rewrite entries that exist, so they name the stable dt. Adds none."""
    if sys.platform == "win32":
        return  # they name the stubs, which do not change
    dt = layout.stable_dt()
    if not (dt.exists() or dt.is_symlink()):
        return
    files: list[str] = []
    if sys.platform == "darwin":
        if _mac_places()["agent"].is_file():
            _mac_agent(dt, True, files)
        return
    places = _linux_places()
    for name, autostart in (("entry", False), ("autostart", True)):
        if places[name].is_file():
            _write(places[name],
                   desktop_entry(places["launcher"], dt, autostart=autostart).encode(), files)
