#!/bin/sh
# Render the design gallery's `elements` scene (every kind of Markdown the editor styles),
# Light and Dark, without opening a window, and compare with the pictures in
# app/tests/snapshots/editor/. `--update` replaces those (look at them first). Linux only:
# fonts and drawing differ elsewhere. The editor's design frames (EDT) are checked by
# `design/render-screens.sh --check`.
set -eu
cd "$(dirname "$0")/../../.."
unset WAYLAND_DISPLAY DISPLAY
cargo build --quiet -p daily-tracker-app --example design-gallery
bin="${CARGO_TARGET_DIR:-target}/debug/examples/design-gallery"
kept=app/tests/snapshots/editor
out="${CARGO_TARGET_DIR:-target}/editor-shots"
[ "${1:-}" = --update ] && out=$kept
rm -rf "$out"
mkdir -p "$out"
for theme in light dark; do
    if ! log=$("$bin" --scene elements --theme "$theme" --size 760x672 --prefer reduce-motion --settle \
        --at 0.3 --snap "$out/elements-$theme.png" 2>&1); then
        echo "FAILED elements $theme: $log" >&2
        exit 1
    fi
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
