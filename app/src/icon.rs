//! The tray glyph and its badges (TRAY-06). The glyph is a placeholder: a page with
//! lines, until the app icon is drawn.

use rune::{Color, TrayIcon};

const SIZE: u32 = 32;

#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub enum IconState {
    #[default]
    Normal,
    /// The plan or the wrap-up is written: a small neutral dot, bottom right.
    Done,
    /// Something failed: a larger red dot, top right.
    Attention,
    /// The glyph at 40%.
    Paused,
}

fn byte(channel: f32) -> u8 {
    (channel.clamp(0.0, 1.0) * 255.0).round() as u8
}

fn put(pixels: &mut [u8], x: u32, y: u32, color: Color, alpha: f32) {
    let at = ((y * SIZE + x) * 4) as usize;
    pixels[at..at + 4].copy_from_slice(&[byte(color.r), byte(color.g), byte(color.b), byte(color.a * alpha)]);
}

/// The outline of a page with a folded corner and three lines.
fn glyph(x: u32, y: u32) -> bool {
    let inside = (6..=25).contains(&x) && (3..=28).contains(&y) && x < y + 17;
    let edge = inside && (x <= 8 || x >= 23 || y <= 5 || y >= 26 || x >= y + 13);
    let line = (11..=20).contains(&x) && matches!(y, 13 | 14 | 17 | 18 | 21 | 22);
    edge || line
}

fn dot(x: u32, y: u32, (cx, cy): (i32, i32), radius: i32) -> bool {
    (x as i32 - cx).pow(2) + (y as i32 - cy).pow(2) <= radius * radius
}

pub fn pixels(state: IconState, ink: Color, muted: Color, danger: Color) -> Vec<u8> {
    let mut out = vec![0u8; (SIZE * SIZE * 4) as usize];
    let strength = if state == IconState::Paused { 0.4 } else { 1.0 };
    for y in 0..SIZE {
        for x in 0..SIZE {
            if glyph(x, y) {
                put(&mut out, x, y, ink, strength);
            }
            match state {
                IconState::Done if dot(x, y, (26, 26), 4) => put(&mut out, x, y, muted, 1.0),
                IconState::Attention if dot(x, y, (24, 7), 7) => put(&mut out, x, y, danger, 1.0),
                _ => {}
            }
        }
    }
    out
}

/// The icon for the current appearance. macOS tints a template image itself, except
/// while a red dot has to stay red.
pub fn tray_icon(state: IconState, dark: bool) -> TrayIcon {
    let k = daily_tracker_theme::kit(dark);
    let data = pixels(state, k.c.text_base, k.c.text_muted, k.c.danger.icon);
    TrayIcon::rgba(SIZE, SIZE, data).template(state != IconState::Attention)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn kit_pixels(state: IconState) -> Vec<u8> {
        let k = daily_tracker_theme::kit(false);
        pixels(state, k.c.text_base, k.c.text_muted, k.c.danger.icon)
    }

    fn alpha(pixels: &[u8], x: u32, y: u32) -> u8 {
        pixels[((y * SIZE + x) * 4 + 3) as usize]
    }

    #[test]
    fn badges_differ_by_place_and_size() {
        let normal = kit_pixels(IconState::Normal);
        let done = kit_pixels(IconState::Done);
        let attention = kit_pixels(IconState::Attention);
        assert_eq!(alpha(&normal, 29, 26), 0);
        assert!(alpha(&done, 29, 26) > 0, "done sits bottom right");
        assert_eq!(alpha(&done, 29, 7), 0);
        assert!(alpha(&attention, 29, 7) > 0, "attention sits top right");
        let paused = kit_pixels(IconState::Paused);
        assert!(alpha(&paused, 7, 10) < alpha(&normal, 7, 10));
    }
}
