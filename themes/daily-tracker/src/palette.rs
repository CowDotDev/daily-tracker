//! Every colour in the app, one set per appearance. This is the only file with raw values.

use rune::{Color, color::hex};
use rune_kit::StateColors;

/// Accent candidates. Blue is the default until the owner picks one.
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub enum Accent {
    #[default]
    Blue,
    Teal,
    Amber,
}

/// One status role: its ink (text and icon) on the window, and a wash with an edge.
#[derive(Clone, Copy, Debug)]
pub struct Status {
    pub fg: Color,
    pub bg: Color,
    pub border: Color,
}

impl From<Status> for StateColors {
    fn from(s: Status) -> Self {
        StateColors { bg: s.bg, fg: s.fg, border: s.border, icon: s.fg }
    }
}

#[derive(Clone, Copy, Debug)]
pub struct Scheme {
    pub bg: Color,
    pub layer_01: Color,
    pub layer_02: Color,
    pub layer_03: Color,
    pub layer_04: Color,
    pub text: Color,
    pub text_muted: Color,
    pub text_faint: Color,
    pub line_soft: Color,
    pub line: Color,
    pub control_edge: Color,
    pub accent: Color,
    pub on_accent: Color,
    pub success: Status,
    pub warning: Status,
    pub danger: Status,
    pub info: Status,
}

fn rgb(code: &str) -> Color {
    hex(code).expect("a literal hex colour")
}

fn status(fg: &str, bg: &str, border: &str) -> Status {
    Status { fg: rgb(fg), bg: rgb(bg), border: rgb(border) }
}

impl Scheme {
    pub fn new(dark: bool, accent: Accent) -> Scheme {
        let (accent, on_accent) = match (accent, dark) {
            (Accent::Blue, false) => ("#2358d6", "#ffffff"),
            (Accent::Blue, true) => ("#8ab0ff", "#0d1830"),
            (Accent::Teal, false) => ("#0b6e65", "#ffffff"),
            (Accent::Teal, true) => ("#5fd1c1", "#04211d"),
            (Accent::Amber, false) => ("#8a5200", "#ffffff"),
            (Accent::Amber, true) => ("#f0b44c", "#2a1a00"),
        };
        let (accent, on_accent) = (rgb(accent), rgb(on_accent));
        if dark {
            Scheme {
                bg: rgb("#151619"),
                layer_01: rgb("#1c1e22"),
                layer_02: rgb("#23262b"),
                layer_03: rgb("#2b2f35"),
                layer_04: rgb("#353a42"),
                text: rgb("#e7e9ed"),
                text_muted: rgb("#aab0ba"),
                text_faint: rgb("#8d94a0"),
                line_soft: rgb("#26292f"),
                line: rgb("#31353c"),
                control_edge: rgb("#6b7280"),
                accent,
                on_accent,
                success: status("#72d391", "#16291e", "#2c5a3c"),
                warning: status("#e9b654", "#2b2313", "#665019"),
                danger: status("#ff938a", "#331c1b", "#71332f"),
                info: status("#8ab0ff", "#18223a", "#34497a"),
            }
        } else {
            Scheme {
                bg: rgb("#ffffff"),
                layer_01: rgb("#f6f7f9"),
                layer_02: rgb("#eef0f3"),
                layer_03: rgb("#e5e8ec"),
                layer_04: rgb("#dadee4"),
                text: rgb("#1a1c21"),
                text_muted: rgb("#4b515b"),
                text_faint: rgb("#626873"),
                line_soft: rgb("#e8eaee"),
                line: rgb("#dadde3"),
                control_edge: rgb("#848b97"),
                accent,
                on_accent,
                success: status("#176b34", "#e8f5ec", "#b4dcc0"),
                warning: status("#7d5000", "#fcf2da", "#e8cf94"),
                danger: status("#b3261e", "#fcebe9", "#eebdb8"),
                info: status("#1f4fc2", "#eaf0fd", "#bccdf4"),
            }
        }
    }
}
