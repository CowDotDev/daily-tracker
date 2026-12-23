#!/bin/sh
# Render app/examples/editor-shots.rs, Light and Dark, without opening a window, and
# compare with the pictures in app/tests/snapshots/editor/. `--update` replaces those
# (look at them first). Linux only: fonts and drawing differ elsewhere.
set -eu
cd "$(dirname "$0")/../../.."
unset WAYLAND_DISPLAY DISPLAY
cargo build --quiet -p daily-tracker-app --example editor-shots
bin="${CARGO_TARGET_DIR:-target}/debug/examples/editor-shots"
kept=app/tests/snapshots/editor
out="${CARGO_TARGET_DIR:-target}/editor-shots"
[ "${1:-}" = --update ] && out=$kept
rm -rf "$out"
mkdir -p "$out"
# The cursor line shows its Markdown only while the text has the keyboard.
plan="${CARGO_TARGET_DIR:-target}/editor-shots-focus.json"
printf '[{"t":0,"focus_key":"editor"}]' >"$plan"
for scene in $("$bin" --list-scenes); do
    for theme in light dark; do
        focus="--script $plan"
        # Nothing is typed into these: no cursor, or a popover that has the keyboard.
        case $scene in edt-05 | edt-06 | edt-08 | elements) focus= ;; esac
        # shellcheck disable=SC2086
        if ! log=$("$bin" --scene "$scene" --theme "$theme" --size 760x672 --prefer reduce-motion --settle \
            --at 0.3 $focus --snap "$out/$scene-$theme.png" 2>&1); then
            echo "FAILED $scene $theme: $log" >&2
            exit 1
        fi
    done
done
[ "$out" = "$kept" ] && exit 0
different=0
for fresh in "$out"/*.png; do
    name=${fresh##*/}
    if ! cmp -s "$fresh" "$kept/$name"; then
        echo "CHANGED $name"
        different=$((different + 1))
    fi
done
for held in "$kept"/*.png; do
    [ -e "$out/${held##*/}" ] || { echo "MISSING ${held##*/}"; different=$((different + 1)); }
done
if [ "$different" -gt 0 ]; then
    echo "$different differ; the new renders are in $out" >&2
    exit 1
fi
echo "the editor renders match"
