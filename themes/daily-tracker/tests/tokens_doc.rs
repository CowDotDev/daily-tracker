//! `design/tokens.md` is generated from the theme, so it can't drift. After changing a
//! token, rewrite it with `DT_BLESS=1 cargo test -p daily-tracker-theme`.

use std::fmt::Write as _;
use std::path::Path;

use daily_tracker_theme::{Accent, Scheme, editor_text, kit, space, window};
use rune::{Color, TextStyle};

fn hex(c: Color) -> String {
    c.hex().chars().take(7).collect()
}

fn size((w, h): (f32, f32)) -> String {
    format!("{w} × {h}")
}

fn style(t: TextStyle) -> String {
    format!("{} / {} · {}", t.size, t.line_height, t.weight)
}

fn document() -> String {
    let (light, dark) = (Scheme::new(false, Accent::Blue), Scheme::new(true, Accent::Blue));
    let mut out = String::from(
        "# Tokens\n\nGenerated from `themes/daily-tracker`; don't edit by hand. Swatches are in \
         [theme/](theme/).\n\n## Colour\n\n| Token | Light | Dark | Used for |\n|---|---|---|---|\n",
    );
    let colours = [
        ("bg", light.bg, dark.bg, "window and panel"),
        ("layer_01", light.layer_01, dark.layer_01, "cards, neutral buttons, tab track"),
        ("layer_02", light.layer_02, dark.layer_02, "raised hover, disabled"),
        ("layer_03", light.layer_03, dark.layer_03, "third elevation"),
        ("layer_04", light.layer_04, dark.layer_04, "off switch track"),
        ("text", light.text, dark.text, "body text"),
        ("text_muted", light.text_muted, dark.text_muted, "labels, hints"),
        ("text_faint", light.text_faint, dark.text_faint, "placeholders"),
        ("line_soft", light.line_soft, dark.line_soft, "quiet separators"),
        ("line", light.line, dark.line, "dividers, card edges"),
        ("control_edge", light.control_edge, dark.control_edge, "fields, checkbox, radio, switch"),
        ("accent", light.accent, dark.accent, "primary button, focus, links, selection"),
        ("on_accent", light.on_accent, dark.on_accent, "text and marks on the accent"),
    ];
    for (name, l, d, use_) in colours {
        let _ = writeln!(out, "| `{name}` | `{}` | `{}` | {use_} |", hex(l), hex(d));
    }

    out.push_str("\n## Status\n\nEach is ink / wash / edge.\n\n| Role | Light | Dark |\n|---|---|---|\n");
    for (name, l, d) in [
        ("success", light.success, dark.success),
        ("warning", light.warning, dark.warning),
        ("danger", light.danger, dark.danger),
        ("info", light.info, dark.info),
    ] {
        let trio = |s: daily_tracker_theme::Status| format!("`{}` `{}` `{}`", hex(s.fg), hex(s.bg), hex(s.border));
        let _ = writeln!(out, "| {name} | {} | {} |", trio(l), trio(d));
    }

    let k = kit(false);
    out.push_str("\n## Type\n\nPoints: size / line height · weight.\n\n| Style | Value |\n|---|---|\n");
    for (name, t) in [
        ("ui", k.ty.ui),
        ("ui_medium", k.ty.ui_medium),
        ("caption", k.ty.small_medium),
        ("mono", k.ty.mono),
        ("editor body", editor_text::BODY),
        ("editor H1", editor_text::HEADING_1),
        ("editor H2", editor_text::HEADING_2),
        ("editor code", editor_text::CODE),
    ] {
        let _ = writeln!(out, "| {name} | {} |", style(t));
    }

    out.push_str("\n## Spacing and radius\n\n| Spacing | Points |\n|---|---|\n");
    for (name, v) in [
        ("xxs", space::XXS),
        ("xs", space::XS),
        ("sm", space::SM),
        ("md", space::MD),
        ("lg", space::LG),
        ("xl", space::XL),
        ("xxl", space::XXL),
    ] {
        let _ = writeln!(out, "| `{name}` | {v} |");
    }
    out.push_str("\n| Radius | Points |\n|---|---|\n");
    let r = k.radius;
    for (name, v) in [("xs", r.xs), ("sm", r.sm), ("md", r.md), ("lg", r.lg), ("xl", r.xl)] {
        let _ = writeln!(out, "| `{name}` | {v} |");
    }

    out.push_str("\n## Window sizes\n\n| Window | Points |\n|---|---|\n");
    for (name, v) in [
        ("quick capture", size(window::CAPTURE)),
        ("quick capture, tallest", format!("{}", window::CAPTURE_MAX_HEIGHT)),
        ("check-in width", format!("{}", window::CHECK_IN_WIDTH)),
        ("check-in, tallest", format!("{}", window::CHECK_IN_MAX_HEIGHT)),
        ("editor", size(window::EDITOR)),
        ("editor, smallest", size(window::EDITOR_MIN)),
        ("settings", size(window::SETTINGS)),
        ("issue panel", size(window::ISSUE)),
        ("update", size(window::UPDATE)),
        ("first run", size(window::FIRST_RUN)),
    ] {
        let _ = writeln!(out, "| {name} | {v} |");
    }
    out
}

#[test]
fn tokens_md_matches_the_theme() {
    let path = Path::new(env!("CARGO_MANIFEST_DIR")).join("../../design/tokens.md");
    let expected = document();
    if std::env::var_os("DT_BLESS").is_some() {
        std::fs::write(&path, &expected).expect("write design/tokens.md");
    }
    let found = std::fs::read_to_string(&path).unwrap_or_default().replace("\r\n", "\n");
    assert!(found == expected, "design/tokens.md is out of date: run DT_BLESS=1 cargo test -p daily-tracker-theme");
}
