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

main() {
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
        PATH="$HOME/.local/bin:$PATH"
        if ! command -v uv >/dev/null 2>&1; then
            echo "Installing uv (https://docs.astral.sh/uv/)"
            curl -LsSf https://astral.sh/uv/install.sh | sh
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
    "$dt" doctor || true

    case ":$PATH:" in
    *":${XDG_BIN_HOME:-$HOME/.local/bin}:"*) ;;
    *) echo "Add ${XDG_BIN_HOME:-$HOME/.local/bin} to your PATH to use dt." ;;
    esac
    echo "Installed. The app starts when you next sign in; to start it now, run daily-tracker-app."
}

main "$@"
