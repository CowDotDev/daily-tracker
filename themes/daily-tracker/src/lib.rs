//! daily-tracker's theme for `rune-kit`. Widgets read tokens from the [`Kit`] built here and
//! spacing from [`space`]; nothing outside this crate names a raw colour.

use rune::{Shadow, TextStyle};
use rune_kit::{CheckboxColors, Kit, PaletteSeed, RadioLook, SwitchLook};

mod palette;

pub use palette::{Accent, Scheme, Status};

/// The 4-point spacing scale (`design/DESIGN.md` §4).
pub mod space {
    pub const XXS: f32 = 2.0;
    pub const XS: f32 = 4.0;
    pub const SM: f32 = 8.0;
    pub const MD: f32 = 12.0;
    pub const LG: f32 = 16.0;
    pub const XL: f32 = 24.0;
    pub const XXL: f32 = 32.0;
}

/// Window sizes in points (`design/DESIGN.md` §3).
pub mod window {
    pub const CAPTURE: (f32, f32) = (560.0, 220.0);
    pub const CAPTURE_MAX_HEIGHT: f32 = 420.0;
    pub const CHECK_IN_WIDTH: f32 = 380.0;
    pub const CHECK_IN_MAX_HEIGHT: f32 = 280.0;
    pub const CHECK_IN_MARGIN: f32 = 24.0;
    pub const EDITOR: (f32, f32) = (760.0, 640.0);
    pub const EDITOR_MIN: (f32, f32) = (520.0, 400.0);
    pub const SETTINGS: (f32, f32) = (800.0, 580.0);
    pub const SETTINGS_SIDEBAR: f32 = 180.0;
    pub const ISSUE: (f32, f32) = (480.0, 520.0);
    pub const UPDATE: (f32, f32) = (480.0, 420.0);
    pub const FIRST_RUN: (f32, f32) = (600.0, 620.0);
}

/// Text styles the editor needs beyond `rune-kit`'s [`rune_kit::Type`].
pub mod editor_text {
    use rune::TextStyle;

    pub const BODY: TextStyle = TextStyle::new(15.0, 400.0).lh(24.0);
    pub const HEADING_1: TextStyle = TextStyle::new(24.0, 600.0).lh(32.0);
    pub const HEADING_2: TextStyle = TextStyle::new(19.0, 600.0).lh(28.0);
    pub const CODE: TextStyle = TextStyle::new(13.0, 400.0).mono().lh(20.0);
}

/// Font files to pass as `AppSpec::fonts`, so every OS renders the same glyphs.
pub const FONTS: &[&[u8]] = &[
    include_bytes!("../assets/Inter-Regular.ttf"),
    include_bytes!("../assets/Inter-Medium.ttf"),
    include_bytes!("../assets/Inter-SemiBold.ttf"),
    include_bytes!("../assets/IBMPlexMono-Regular.ttf"),
];

/// `(sans, mono)` family names to pass as `AppSpec::families`.
pub const FAMILIES: (&str, &str) = ("Inter", "IBM Plex Mono");

/// The kit for one appearance, with the default accent.
pub fn kit(dark: bool) -> Kit {
    kit_with_accent(dark, Accent::default())
}

/// The kit for one appearance with another accent, for comparing candidates.
pub fn kit_with_accent(dark: bool, accent: Accent) -> Kit {
    let s = Scheme::new(dark, accent);
    let mut k = Kit::from_palette(PaletteSeed { bg: s.bg, fg: s.text, accent: s.accent });

    let c = &mut k.c;
    c.layer_01 = s.layer_01;
    c.layer_02 = s.layer_02;
    c.layer_03 = s.layer_03;
    c.layer_04 = s.layer_04;
    c.bg_button_neutral = s.layer_01;
    c.surface_base = s.layer_01;
    c.surface_weak = s.layer_01;
    c.surface_raised = s.layer_01;
    c.surface_raised_base = s.layer_01;
    c.surface_raised_hover = s.layer_02;
    c.surface_disabled = s.layer_02;

    c.text_muted = s.text_muted;
    c.text_weak = s.text_muted;
    c.text_faint = s.text_faint;
    c.icon_muted = s.text_muted;
    c.icon_faint = s.text_faint;
    c.icon_weaker = s.text_faint;

    // `ButtonVariant::Contrast` is the one primary button, so "contrast" means the accent here.
    c.bg_contrast = s.accent;
    c.text_contrast = s.on_accent;
    c.icon_contrast = s.on_accent;
    c.submit_fg = s.on_accent;
    c.submit_icon = s.on_accent;
    c.bg_icon_button_contrast = s.accent;
    c.knob = s.text_muted;
    c.knob_on = s.on_accent;

    // `border_base` decorates (cards, dividers); `border_strong` marks a control's edge.
    c.border_muted = s.line_soft;
    c.border_base = s.line;
    c.border_strong = s.control_edge;
    c.std_border = s.control_edge;
    c.border_focus = s.accent;

    c.success = s.success.into();
    c.warning = s.warning.into();
    c.danger = s.danger.into();
    c.info = s.info.into();

    // Rings are set per elevation, because fields need a stronger edge than cards.
    k.ring = None;
    let ring = |color| Shadow { spread: 0.5, color, ..Shadow::default() };
    let e = &mut k.elevation;
    for layers in [&mut e.raised, &mut e.floating, &mut e.overlay, &mut e.button_neutral, &mut e.elements, &mut e.md] {
        for layer in layers.iter_mut().filter(|layer| layer.blur == 0.0) {
            layer.color = s.line;
        }
    }
    k.elevation = std::mem::take(&mut k.elevation).with_input([ring(s.control_edge)]);

    let mut checkbox = CheckboxColors::kit(&k);
    checkbox.fill = s.accent;
    checkbox.border = s.accent;
    checkbox.mark = s.on_accent;
    checkbox.unchecked_border = Some(s.control_edge);
    k.metrics.checkbox = Some(checkbox);

    // Flat: a sheen on the knob would undo its contrast with the track.
    k.metrics.radio_look = Some(RadioLook::flat(&k));

    let mut switch = SwitchLook::flat(&k);
    switch.track_border = 1.0;
    switch.track_border_off = s.control_edge;
    k.metrics.switch_look = Some(switch);

    k
}

/// The type style for a section's scope badge and other captions.
pub fn caption(k: &Kit) -> TextStyle {
    k.ty.small_medium
}
