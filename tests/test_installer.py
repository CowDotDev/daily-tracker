"""`install.sh`, run from start to end with stand-ins for every program that could reach
the network or change the machine. HOME and the temporary folder are in the sandbox."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

import support

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import release  # noqa: E402

# The only real programs the script can find; `curl`, `uv`, `uname` and `dt` are fakes.
TOOLS = ("sh", "cat", "chmod", "cut", "mkdir", "mktemp", "rm")

DT = """#!/bin/sh
exit 0
"""

# `uv tool run … dt update bootstrap` puts `dt` in its stable place.
UV = f"""#!/bin/sh
bin="${{XDG_BIN_HOME:-$HOME/.local/bin}}"
mkdir -p "$bin"
cat >"$bin/dt" <<'END'
{DT}END
chmod +x "$bin/dt"
"""

# uv's installer, with its choice of folder.
UV_INSTALLER = """
if [ -n "${UV_INSTALL_DIR:-}" ]; then dir=$UV_INSTALL_DIR
elif [ -n "${UV_UNMANAGED_INSTALL:-}" ]; then dir=$UV_UNMANAGED_INSTALL
elif [ -n "${XDG_BIN_HOME:-}" ]; then dir=$XDG_BIN_HOME
elif [ -n "${XDG_DATA_HOME:-}" ]; then dir=$XDG_DATA_HOME/../bin
else dir=$HOME/.local/bin
fi
mkdir -p "$dir"
cat "$FAKE_DIST/uv" >"$dir/uv"
chmod +x "$dir/uv"
echo "fake-uv-installed UV_NO_MODIFY_PATH=${UV_NO_MODIFY_PATH:-}"
"""

# Writes what it is asked to download, or prints it, as for uv's installer.
CURL = """#!/bin/sh
out=
while [ $# -gt 0 ]; do
    case $1 in
    -o) out=$2; shift ;;
    esac
    url=$1
    shift
done
if [ -n "$out" ]; then
    case $url in
    *.whl) cat "$FAKE_DIST"/*.whl >"$out" ;;
    *) cat "$FAKE_DIST/constraints.txt" >"$out" ;;
    esac
else
    cat "$FAKE_DIST/uv-installer.sh"
fi
"""

UNAME = """#!/bin/sh
echo "${FAKE_UNAME:-Linux}"
"""


@unittest.skipUnless(os.name == "posix" and shutil.which("sh"), "needs a POSIX shell")
class PathWarning(support.Sandbox):
    """Whether the installer says that your shell will not find `dt`."""

    def setUp(self):
        super().setUp()
        self.home = self.root / "home"
        self.bin = self.home / ".local/bin"
        self.tools = self.root / "tools"
        self.dist = self.root / "dist"
        for folder in (self.home, self.tools, self.dist, self.root / "tmp"):
            folder.mkdir()
        for name in TOOLS:
            (self.tools / name).symlink_to(shutil.which(name))
        checksum = shutil.which("sha256sum")
        name = "sha256sum" if checksum else "shasum"  # macOS may only have the second
        (self.tools / name).symlink_to(checksum or shutil.which(name))
        self.program(self.tools / "curl", CURL)
        self.program(self.tools / "uname", UNAME)

        (self.dist / "daily_tracker-0.2.0-py3-none-any.whl").write_bytes(b"wheel")
        (self.dist / "constraints.txt").write_bytes(b"typer==1\n")
        (self.dist / "uv").write_text(UV, "utf-8")
        (self.dist / "uv-installer.sh").write_text(UV_INSTALLER, "utf-8")
        release.installers(self.dist, repo="someone/x", tag="v0.2.0", channel="stable")

    def program(self, path: Path, text: str) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, "utf-8")
        path.chmod(0o755)

    def install(self, *on_path: Path | str, uv: str = "on PATH", shell: str = "/bin/zsh",
                **env: str) -> str:
        """Runs the installer and returns what it printed. `uv` says where it is."""
        if uv == "on PATH":
            self.program(self.tools / "uv", UV)
        elif uv == "off PATH":  # installed before, in a folder the shell may not search
            self.program(self.bin / "uv", UV)
        path = os.pathsep.join([str(self.tools), *map(str, on_path)])
        done = subprocess.run(
            [str(self.tools / "sh"), str(self.dist / "install.sh")],
            env={"HOME": str(self.home), "PATH": path, "SHELL": shell,
                 "TMPDIR": str(self.root / "tmp"), "DT_TEST_ROOT": str(self.root),
                 "FAKE_DIST": str(self.dist), **env},
            capture_output=True, text=True, timeout=60, start_new_session=True)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        return done.stdout

    def assert_warns(self, printed: str, file: str, line: str) -> None:
        end = printed.rstrip("\n").split("\n")[-7:]
        self.assertIn("is not on your PATH", "\n".join(end), printed)
        self.assertIn(f"Add this line to {file}, then open a new terminal:", end, printed)
        self.assertIn(f"    {line}", end, printed)

    LINE = 'export PATH="$HOME/.local/bin:$PATH"'

    def test_warns_when_the_folder_is_missing(self):
        self.assert_warns(self.install(), "~/.zshrc", self.LINE)

    def test_warns_when_uv_is_off_the_path_too(self):
        printed = self.install(uv="off PATH")
        self.assertNotIn("fake-uv-installed", printed)
        self.assert_warns(printed, "~/.zshrc", self.LINE)

    def test_warns_after_installing_uv(self):
        printed = self.install(uv="none")
        self.assertIn("fake-uv-installed", printed)
        self.assert_warns(printed, "~/.zshrc", self.LINE)

    def test_quiet_when_the_folder_is_on_the_path(self):
        for on_path in (str(self.bin), f"{self.bin}/"):
            with self.subTest(on_path):
                self.assertNotIn("your PATH", self.install(on_path))

    def test_quiet_after_installing_uv_when_the_folder_is_on_the_path(self):
        printed = self.install(self.bin, uv="none")
        self.assertIn("fake-uv-installed", printed)
        self.assertNotIn("your PATH", printed)

    def test_the_line_and_the_file_suit_the_shell(self):
        bash = "/bin/bash"
        fish = 'fish_add_path "$HOME/.local/bin"'
        for shell, env, file, line in (
                (bash, {}, "~/.bashrc", self.LINE),
                (bash, {"FAKE_UNAME": "Darwin"}, "~/.bash_profile", self.LINE),
                ("/usr/local/bin/fish", {}, "~/.config/fish/config.fish", fish),
                ("/bin/dash", {}, "~/.profile", self.LINE),
                ("", {}, "~/.profile", self.LINE),
                ("/bin/zsh", {"ZDOTDIR": f"{self.home}/zsh"}, "~/zsh/.zshrc", self.LINE)):
            with self.subTest(shell=shell, **env):
                self.assert_warns(self.install(shell=shell, **env), file, line)

    def test_bash_on_macos_keeps_to_the_file_it_already_reads(self):
        # A new ~/.bash_profile would stop bash reading ~/.profile.
        (self.home / ".profile").write_text("", "utf-8")
        printed = self.install(shell="/bin/bash", FAKE_UNAME="Darwin")
        self.assert_warns(printed, "~/.profile", self.LINE)

    def test_a_folder_of_your_own_is_named_in_full(self):
        folder = self.root / "my programs"
        printed = self.install(self.bin, XDG_BIN_HOME=str(folder))
        self.assert_warns(printed, "~/.zshrc", f'export PATH="{folder}:$PATH"')

    def test_no_shell_file_is_written(self):
        self.install(uv="none")
        self.assertEqual(sorted(p.name for p in self.home.iterdir()), [".local"])

    def test_finds_the_uv_it_installs_wherever_that_goes(self):
        for name in ("XDG_BIN_HOME", "XDG_DATA_HOME", "UV_INSTALL_DIR", "UV_UNMANAGED_INSTALL"):
            with self.subTest(name):
                env = {name: str(self.root / name.lower() / "of mine")}
                self.assertIn("fake-uv-installed UV_NO_MODIFY_PATH=1",
                              self.install(uv="none", **env))
                # Next time it is found there.
                self.assertNotIn("fake-uv-installed", self.install(uv="none", **env))


if __name__ == "__main__":
    unittest.main()
