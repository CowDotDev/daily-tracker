//! WCAG AA for every pair the theme defines: 4.5:1 for text, 3:1 for control edges, marks
//! and focus rings (`design/DESIGN.md` §6). Opaque colours only, so no compositing here.

use daily_tracker_theme::{Accent, Scheme};
use rune::Color;

const ACCENTS: [Accent; 3] = [Accent::Blue, Accent::Teal, Accent::Amber];

fn ratio(a: Color, b: Color) -> f32 {
    let (a, b) = (a.luminance(), b.luminance());
    (a.max(b) + 0.05) / (a.min(b) + 0.05)
}

fn schemes() -> impl Iterator<Item = (String, Scheme)> {
    [false, true].into_iter().flat_map(|dark| {
        ACCENTS.map(|accent| {
            let mode = if dark { "dark" } else { "light" };
            (format!("{mode} {accent:?}"), Scheme::new(dark, accent))
        })
    })
}

fn check(minimum: f32, pairs: impl Fn(&Scheme) -> Vec<(&'static str, Color, Color)>) {
    let mut failures = Vec::new();
    for (name, scheme) in schemes() {
        for (pair, fg, bg) in pairs(&scheme) {
            let got = ratio(fg, bg);
            if got < minimum {
                failures.push(format!("{name}: {pair} is {got:.2}:1, needs {minimum}:1"));
            }
        }
    }
    assert!(failures.is_empty(), "\n{}", failures.join("\n"));
}

#[test]
fn text_is_readable_on_every_surface() {
    check(4.5, |s| {
        let mut pairs = Vec::new();
        for (surface, bg) in [("bg", s.bg), ("layer_01", s.layer_01), ("layer_02", s.layer_02)] {
            pairs.extend([
                (surface, s.text, bg),
                (surface, s.text_muted, bg),
                (surface, s.text_faint, bg),
                (surface, s.accent, bg),
                (surface, s.success.fg, bg),
                (surface, s.warning.fg, bg),
                (surface, s.danger.fg, bg),
            ]);
        }
        pairs
    });
}

#[test]
fn status_washes_keep_their_text_readable() {
    check(4.5, |s| {
        [("success", s.success), ("warning", s.warning), ("danger", s.danger), ("info", s.info)]
            .into_iter()
            .flat_map(|(name, status)| {
                [(name, status.fg, status.bg), (name, s.text, status.bg), (name, s.text_muted, status.bg)]
            })
            .collect()
    });
}

#[test]
fn the_primary_button_label_is_readable() {
    check(4.5, |s| vec![("on_accent", s.on_accent, s.accent)]);
}

#[test]
fn control_edges_and_focus_rings_stand_out() {
    check(3.0, |s| {
        vec![
            ("edge on bg", s.control_edge, s.bg),
            ("edge on layer_01", s.control_edge, s.layer_01),
            ("focus on bg", s.accent, s.bg),
            ("focus on layer_01", s.accent, s.layer_01),
            ("off switch knob on its track", s.text_muted, s.layer_04),
        ]
    });
}

#[test]
fn the_kit_uses_the_scheme() {
    for dark in [false, true] {
        let k = daily_tracker_theme::kit(dark);
        let s = Scheme::new(dark, Accent::Blue);
        assert_eq!(k.dark, dark);
        assert_eq!(k.c.bg_base, s.bg);
        assert_eq!(k.c.text_base, s.text);
        assert_eq!(k.c.bg_contrast, s.accent);
        assert_eq!(k.c.text_contrast, s.on_accent);
        assert_eq!(k.c.border_focus, s.accent);
    }
}
