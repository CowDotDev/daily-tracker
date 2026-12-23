#!/bin/sh
# Install daily-tracker for this user on Linux or macOS (plan §16.7):
#
#   curl -fsSL https://github.com/@REPO@/releases/latest/download/install.sh | sh
#
# It installs `uv` if there is none, downloads this release's Python package, checks it,
# and lets it do the rest: the newest version of the channel (set DT_CHANNEL=edge for
# every build of the main branch), verified and installed side by side. No root, no
# token. Nothing runs until the whole script has arrived.
set -eu

fail() {
    echo "daily-tracker: $1" >&2
    exit 1
}

checksum() { # file
    if command -v sha256sum >/dev/null 2>&1; then
        sha256sum "$1" | cut -d ' ' -f 1
    else
        shasum -a 256 "$1" | cut -d ' ' -f 1
    fi
}

fetch() { # url file sha256
    curl -fsSL -o "$2" "$1" || fail "could not download $1"
    [ "$(checksum "$2")" = "$3" ] || fail "$1 does not match its checksum"
}

# Where uv's installer puts uv: the same choices, in the same order.
uv_folder() {
    forced=${UV_INSTALL_DIR:-${UV_UNMANAGED_INSTALL:-}}
    if [ -n "$forced" ]; then
        echo "$forced"
    elif [ -n "${XDG_BIN_HOME:-}" ]; then
        echo "$XDG_BIN_HOME"
    elif [ -n "${XDG_DATA_HOME:-}" ]; then
        echo "$XDG_DATA_HOME/../bin"
    else
        echo "$HOME/.local/bin"
    fi
}

# `dt` is no use if your shell cannot find it: say what to add, and where. Only say it;
# your shell's files are yours to edit.
path_hint() { # folder path
    case ":$2:" in
    *":$1:"* | *":$1/:"*) return ;;
    esac
    folder=$1
    case $folder in
    "$HOME"/*) folder="\$HOME${folder#"$HOME"}" ;;
    esac
    line="export PATH=\"$folder:\$PATH\""
    shell=${SHELL:-}
    case ${shell##*/} in
    zsh) file=${ZDOTDIR:-$HOME}/.zshrc ;;
    bash)
        file=$HOME/.bashrc
        # A Mac's terminal starts a login shell, which reads the first of these it finds.
        if [ "$(uname -s)" = Darwin ]; then
            file=$HOME/.bash_profile
            for found in "$HOME/.profile" "$HOME/.bash_login" "$HOME/.bash_profile"; do
                [ ! -f "$found" ] || file=$found
            done
        fi
        ;;
    fish)
        file=${XDG_CONFIG_HOME:-$HOME/.config}/fish/config.fish
        line="fish_add_path \"$folder\""
        ;;
    *) file=$HOME/.profile ;;
    esac
    case $file in
    "$HOME"/*) file="~${file#"$HOME"}" ;;
    esac
    printf '\n%s is not on your PATH, so your terminal will not find dt.\n' "$1"
    printf 'Add this line to %s, then open a new terminal:\n\n    %s\n\n' "$file" "$line"
}

main() {
    # What your shell searches. This script adds to its own PATH further down.
    started_path=$PATH
    repo='@REPO@'
    channel=${DT_CHANNEL:-@CHANNEL@}
    case $channel in stable | edge) ;; *) fail "DT_CHANNEL is stable or edge" ;; esac
    case $(uname -s) in
    Linux | Darwin) ;;
    *) fail "this installer is for Linux and macOS; on Windows use install.ps1" ;;
    esac
    command -v curl >/dev/null 2>&1 || fail "curl is needed"

    base="https://github.com/$repo"
    # The tests point both this script and dt at a server on this machine.
    if [ -n "${DT_TEST_ROOT:-}" ] && [ -n "${DT_UPDATE_BASE_URL:-}" ]; then
        base="$DT_UPDATE_BASE_URL/$repo"
    fi
    from="$base/releases/download/@TAG@"

    if ! command -v uv >/dev/null 2>&1; then
        PATH="$(uv_folder):$HOME/.local/bin:$PATH"
        if ! command -v uv >/dev/null 2>&1; then
            echo "Installing uv (https://docs.astral.sh/uv/)"
            # Your shell's files are yours to edit; uv's installer is told the same.
            curl -LsSf https://astral.sh/uv/install.sh | UV_NO_MODIFY_PATH=1 sh
        fi
    fi

    work=$(mktemp -d)
    trap 'rm -rf "$work"' EXIT
    fetch "$from/@WHEEL@" "$work/@WHEEL@" '@WHEEL_SHA256@'
    fetch "$from/constraints.txt" "$work/constraints.txt" '@CONSTRAINTS_SHA256@'

    uv tool run --from "$work/@WHEEL@" --constraints "$work/constraints.txt" \
        dt update bootstrap --repo "$repo" --channel "$channel" ||
        fail "nothing was installed"

    dt="${XDG_BIN_HOME:-$HOME/.local/bin}/dt"
    if ! "$dt" vault show >/dev/null 2>&1; then
        folder=
        # Piped into sh, the script itself is on stdin; ask on the terminal.
        if (: </dev/tty) 2>/dev/null; then
            printf 'Folder of your notes (Obsidian vault), or Enter to do this later: '
            read -r folder </dev/tty || folder=
        fi
        case $folder in
        "~"/*) folder="$HOME/${folder#??}" ;;
        esac
        if [ -n "$folder" ]; then
            "$dt" init --vault "$folder" || echo "Run \`dt init --vault <folder>\` to try again."
        else
            echo "Later: dt init --vault <folder>"
        fi
    fi
    "$dt" app start || true
    "$dt" doctor || true

    echo "Installed. The app also starts each time you sign in."
    path_hint "${XDG_BIN_HOME:-$HOME/.local/bin}" "$started_path"
}

main "$@"
