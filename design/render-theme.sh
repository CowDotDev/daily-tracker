#!/bin/sh
# Render the theme review sheets to design/theme/, Light and Dark, without opening a window.
# The display variables are removed so that nothing can appear on the desktop even if the
# snapshot flags were ignored.
set -eu
cd "$(dirname "$0")/.."
unset WAYLAND_DISPLAY DISPLAY
mkdir -p design/theme

render() { # scene width height
    for theme in light dark; do
        cargo run --quiet -p daily-tracker-app --example token-sheet -- \
            --scene "$1" --theme "$theme" --size "$2x$3" --snap "design/theme/$1-$theme.png"
    done
}

render tokens 900 1100
render components 900 1200
render sample 620 480
