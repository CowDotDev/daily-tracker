//! Shared pieces of the gallery: text, buttons, fields, status lines and window frames.

use daily_tracker_theme::space;
use rune::{Chrome, Color, El, Icon, TextEdit, col, el, icon, row, text};
use rune_kit::{Button, ButtonVariant, ControlSize, Kit, Spinner, State as Look, Switch, TextArea, TextInput, glyphs};

/// What a view needs besides the frame it draws.
pub struct Ui {
    pub k: Kit,
    pub mac: bool,
    /// Popups, drawn over the window.
    pub layer: Vec<El>,
    /// Compact controls (capture and check-in) or standard ones.
    pub compact: bool,
}

/// Height of the drawn title bar, divider included.
pub const TITLE_BAR: f32 = 32.0;
/// Canvas left around a panel or menu.
pub const MARGIN: f32 = space::XL;
/// The frame of every app window. macOS keeps its title bar above the content: Rune's
/// default runs the content under it, behind the close, minimise and zoom buttons.
pub const FRAME: Chrome = Chrome { full_size_content: false, ..Chrome::DEFAULT };

#[derive(Clone, Copy)]
pub enum Press {
    Primary,
    Neutral,
    Ghost,
    Danger,
}

impl Ui {
    /// A key hint, spelled for the platform. `Mod` is ⌘ on macOS and Ctrl elsewhere.
    pub fn keys(&self, hint: &str) -> String {
        if !self.mac {
            return hint.replace("Mod+", "Ctrl+");
        }
        hint.replace("Mod+Shift+", "⇧⌘").replace("Mod+", "⌘").replace("Shift+", "⇧").replace("Enter", "⏎")
    }

    /// The global capture hotkey: the plan's default for each platform.
    pub fn hotkey(&self) -> &'static str {
        if self.mac { "⌥⌘N" } else { "Ctrl+Alt+N" }
    }

    pub fn text(&self, s: impl Into<String>) -> El {
        text(s.into()).font(self.k.ty.ui).color(self.k.c.text_base).wrap()
    }

    pub fn strong(&self, s: impl Into<String>) -> El {
        text(s.into()).font(self.k.ty.ui_medium).color(self.k.c.text_base)
    }

    pub fn muted(&self, s: impl Into<String>) -> El {
        text(s.into()).font(self.k.ty.ui).color(self.k.c.text_muted).wrap()
    }

    pub fn caption(&self, s: impl Into<String>) -> El {
        text(s.into()).font(self.k.ty.small_medium).color(self.k.c.text_muted)
    }

    pub fn mono(&self, s: impl Into<String>) -> El {
        text(s.into()).font(self.k.ty.mono).color(self.k.c.text_base)
    }

    pub fn title(&self, s: impl Into<String>) -> El {
        text(s.into()).font(self.k.ty.body_medium).color(self.k.c.text_base)
    }

    fn size(&self) -> ControlSize {
        if self.compact { ControlSize::Regular } else { ControlSize::Large }
    }

    fn button_base(&self, label: &str, press: Press) -> Button {
        let variant = match press {
            Press::Primary => ButtonVariant::Contrast,
            Press::Neutral => ButtonVariant::Neutral,
            Press::Ghost => ButtonVariant::Ghost,
            Press::Danger => ButtonVariant::Danger,
        };
        Button::new(label).variant(variant).control_size(self.size())
    }

    pub fn button(&self, label: &str, press: Press) -> El {
        self.button_base(label, press).build(&self.k)
    }

    pub fn disabled(&self, label: &str, press: Press) -> El {
        self.button_base(label, press).disabled(true).build(&self.k)
    }

    /// The button that has keyboard focus in this state.
    pub fn focused(&self, label: &str, press: Press) -> El {
        self.button_base(label, press).state(Look::Focus).build(&self.k)
    }

    /// A single-line field. An empty `value` shows the placeholder.
    pub fn input(&self, label: &str, value: &str, placeholder: &str, width: f32, focused: bool) -> El {
        let edit = TextEdit::new(value);
        let mut field = TextInput::new(&edit).label(label).placeholder(placeholder).width(Some(width));
        if focused {
            field = field.state(Look::Focus);
        }
        field.build(&self.k)
    }

    pub fn read_only_input(&self, label: &str, value: &str, width: f32) -> El {
        let edit = TextEdit::new(value);
        TextInput::new(&edit).label(label).width(Some(width)).read_only(true).build(&self.k)
    }

    /// A field that grows with its text.
    pub fn area(&self, label: &str, value: &str, placeholder: &str, width: f32, focused: bool) -> El {
        let edit = TextEdit::new(value);
        let mut field = TextArea::new(&edit).label(label).placeholder(placeholder).width(Some(width)).auto_grow(1, 8);
        if focused {
            field = field.state(Look::Focus);
        }
        field.build(&self.k)
    }

    /// A switch with no visible label of its own; `label` is its accessible name.
    pub fn switch(&self, label: &str, on: bool) -> El {
        Switch::new(on).build(&self.k).label(label)
    }

    pub fn icon(&self, i: &'static Icon, color: Color) -> El {
        icon(i, 16.0).color(color)
    }

    fn line(&self, lead: El, message: impl Into<String>) -> El {
        row().gap(space::SM).center_y().child(lead).child(self.text(message))
    }

    pub fn ok(&self, message: impl Into<String>) -> El {
        self.line(self.icon(&glyphs::CIRCLE_CHECK, self.k.c.success.fg), message)
    }

    pub fn fail(&self, message: impl Into<String>) -> El {
        self.line(self.icon(&glyphs::CIRCLE_X, self.k.c.danger.fg), message)
    }

    pub fn warn(&self, message: impl Into<String>) -> El {
        self.line(self.icon(&glyphs::WARNING, self.k.c.warning.fg), message)
    }

    pub fn pending(&self, message: impl Into<String>) -> El {
        self.line(self.icon(&glyphs::DASH, self.k.c.text_muted), message)
    }

    pub fn busy(&self, message: impl Into<String>) -> El {
        self.line(Spinner::new().build(&self.k), message)
    }

    pub fn divider(&self) -> El {
        el().w_full().h(1.0).fill(self.k.c.border_base)
    }

    /// A row with `left` at the start and `right` at the end.
    pub fn split(&self, left: El, right: El) -> El {
        row().w_full().gap(space::SM).justify_between().center_y().child(left).child(right)
    }

    pub fn buttons(&self, items: impl IntoIterator<Item = El>) -> El {
        row().gap(space::SM).center_y().children(items)
    }

    /// A floating panel: header, body and footer separated by rules.
    pub fn panel(&self, width: f32, header: Option<El>, body: El, footer: Option<El>) -> El {
        let k = &self.k;
        k.elevate(self.sheet(width, header, body, footer).radius(k.radius.xl), &k.elevation.overlay)
    }

    /// A panel's layout, square and flat: what fills a window of its own.
    pub fn sheet(&self, width: f32, header: Option<El>, body: El, footer: Option<El>) -> El {
        let mut card = col().w(width).fill(self.k.c.bg_base);
        if let Some(header) = header {
            card = card.child(row().w_full().padding(space::MD).child(header)).child(self.divider());
        }
        card = card.child(col().w_full().padding(space::MD).gap(space::SM).child(body));
        if let Some(footer) = footer {
            card = card.child(self.divider()).child(row().w_full().padding(space::MD).child(footer));
        }
        card
    }

    /// The crop target around a panel or menu, so the render keeps its shadow.
    pub fn shot(&self, content: El) -> El {
        col().key("shot").padding(MARGIN).items_start().gap(space::MD).child(content)
    }

    /// Width of a field inside a panel of `width`.
    pub fn inner(width: f32) -> f32 {
        width - 2.0 * space::MD - 2.0
    }

    fn title_bar(&self, title: &str, width: f32) -> El {
        let k = &self.k;
        let name = row().w_full().h_full().center_y().justify_center().child(self.caption(title));
        let dot = |c: Color| el().size(12.0, 12.0).radius(6.0).fill(c);
        let controls = if self.mac {
            row()
                .w_full()
                .h_full()
                .px(space::MD)
                .gap(space::SM)
                .center_y()
                .child(dot(k.c.danger.icon))
                .child(dot(k.c.warning.icon))
                .child(dot(k.c.success.icon))
        } else {
            row()
                .w_full()
                .h_full()
                .px(space::MD)
                .gap(space::LG)
                .center_y()
                .justify_end()
                .child(icon(&glyphs::DASH, 14.0).color(k.c.text_muted))
                .child(el().size(10.0, 10.0).border(1.0, k.c.text_muted))
                .child(icon(&glyphs::CLOSE, 14.0).color(k.c.text_muted))
        };
        el().size(width, TITLE_BAR - 1.0)
            .fill(k.c.layer_01)
            .child(name.absolute(0.0, 0.0).size(width, TITLE_BAR - 1.0))
            .child(controls.absolute(0.0, 0.0).size(width, TITLE_BAR - 1.0))
    }

    /// A native window at its real client size, under a drawn title bar.
    pub fn window(&self, title: &str, (width, height): (f32, f32), content: El) -> El {
        col()
            .key("shot")
            .size(width, height + TITLE_BAR)
            .fill(self.k.c.bg_base)
            .child(self.title_bar(title, width))
            .child(self.divider())
            .child(col().w(width).h(height).clip_rounded(0.0).child(content))
    }

    /// Header, scrolling middle and a footer of actions, as standard windows use.
    pub fn page(&self, header: Option<El>, body: El, footer: Option<El>) -> El {
        let mut page = col().w_full().h_full();
        if let Some(header) = header {
            page = page.child(row().w_full().padding(space::LG).child(header)).child(self.divider());
        }
        page = page.child(col().w_full().grow(1.0).padding(space::LG).gap(space::MD).child(body));
        if let Some(footer) = footer {
            page = page.child(self.divider()).child(col().w_full().padding(space::LG).child(footer));
        }
        page
    }
}

/// A click on nothing inside `area` leaves the field being typed in focused. Rune blurs on
/// a press that has no target, so the area has to be one. An empty long-press handler does
/// that without announcing the area as clickable.
pub fn keeps_keys<S: 'static>(area: El) -> El {
    area.preserve_focus_on_press(true).on_long_press(|_: &mut S, _, _| {})
}
