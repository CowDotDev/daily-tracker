//! Theme review sheet: tokens, the `rune-kit` components the wireframes use, and a density
//! sample. Render it headlessly with `design/render-theme.sh`; without `--snap` this
//! opens a window.

use daily_tracker_theme::{Accent, FAMILIES, FONTS, Scheme, Status, editor_text, kit_with_accent, space, window};
use rune::{AppSpec, Color, Cx, El, TextEdit, TextStyle, col, el, row, text};
use rune_kit::{
    Badge, BadgeVariant, Button, ButtonVariant, Callout, Checkbox, Collapsible, ControlSize, Field, Keybind, Kit,
    ListRow, Progress, ProgressCircle, RadioGroup, RadioItem, SegmentedControl, Select, SelectAppearance, Spinner,
    State as Look, Switch, TextInput, Toast,
};

const TABS: [&str; 6] = ["Log", "Todo", "Thought", "Meeting", "Snippet", "Note"];

#[derive(Clone, Copy, Default)]
enum Sheet {
    #[default]
    Tokens,
    Components,
    Sample,
}

struct State {
    sheet: Sheet,
    accent: Accent,
    empty: TextEdit,
    filled: TextEdit,
    bad: TextEdit,
}

impl Default for State {
    fn default() -> Self {
        State {
            sheet: Sheet::Tokens,
            accent: Accent::Blue,
            empty: TextEdit::new(""),
            filled: TextEdit::new("Fixed the flaky retry test in payments-api #flaky-tests"),
            bad: TextEdit::new("16:00"),
        }
    }
}

fn label(k: &Kit, s: impl Into<String>) -> El {
    text(s.into()).font(k.ty.small_medium).color(k.c.text_muted)
}

fn body(k: &Kit, s: impl Into<String>) -> El {
    text(s.into()).font(k.ty.ui).color(k.c.text_base)
}

fn muted(k: &Kit, s: impl Into<String>) -> El {
    text(s.into()).font(k.ty.ui).color(k.c.text_muted)
}

fn section(k: &Kit, title: &str, content: El) -> El {
    col()
        .w_full()
        .gap(space::SM)
        .child(text(title.to_owned()).font(k.ty.body_medium).color(k.c.text_base))
        .child(content)
}

fn line() -> El {
    row().w_full().gap(space::MD).center_y()
}

fn opaque_hex(c: Color) -> String {
    c.hex().chars().take(7).collect()
}

fn swatch(k: &Kit, name: &str, c: Color) -> El {
    col()
        .w(120.0)
        .gap(space::XXS)
        .child(el().w_full().h(40.0).radius(k.radius.md).fill(c).border(1.0, k.c.border_base))
        .child(body(k, name))
        .child(text(opaque_hex(c)).font(k.ty.mono).color(k.c.text_muted))
}

fn status_chip(k: &Kit, name: &str, s: Status) -> El {
    col()
        .w(186.0)
        .padding(space::MD)
        .gap(space::XXS)
        .radius(k.radius.md)
        .fill(s.bg)
        .border(1.0, s.border)
        .child(text(name.to_owned()).font(k.ty.ui_medium).color(s.fg))
        .child(body(k, "Body text on the wash"))
        .child(muted(k, "Muted text"))
}

fn type_row(k: &Kit, name: &str, style: TextStyle, sample: &str) -> El {
    line().child(label(k, name).w(150.0)).child(text(sample.to_owned()).font(style).color(k.c.text_base))
}

fn tokens(s: &State, k: &Kit) -> El {
    let scheme = Scheme::new(k.dark, s.accent);
    let surfaces = line()
        .flex_wrap()
        .child(swatch(k, "bg", scheme.bg))
        .child(swatch(k, "layer 1", scheme.layer_01))
        .child(swatch(k, "layer 2", scheme.layer_02))
        .child(swatch(k, "layer 3", scheme.layer_03))
        .child(swatch(k, "layer 4", scheme.layer_04));
    let inks = line()
        .flex_wrap()
        .child(swatch(k, "text", scheme.text))
        .child(swatch(k, "muted", scheme.text_muted))
        .child(swatch(k, "faint", scheme.text_faint))
        .child(swatch(k, "line", scheme.line))
        .child(swatch(k, "control edge", scheme.control_edge));

    let accents = line().flex_wrap().children([Accent::Blue, Accent::Teal, Accent::Amber].map(|accent| {
        let a = kit_with_accent(k.dark, accent);
        col()
            .w(250.0)
            .padding(space::MD)
            .gap(space::SM)
            .radius(a.radius.lg)
            .border(1.0, a.c.border_base)
            .child(text(format!("{accent:?} {}", opaque_hex(a.c.bg_accent))).font(a.ty.ui_medium).color(a.c.text_base))
            .child(
                line()
                    .child(Button::new("Save").variant(ButtonVariant::Contrast).build(&a))
                    .child(Switch::new(true).build(&a).label("Example switch"))
                    .child(Checkbox::new(true).build(&a).label("Example checkbox"))
                    .child(text("Open note").font(a.ty.ui).color(a.c.text_accent)),
            )
    }));

    let states = line()
        .flex_wrap()
        .child(status_chip(k, "ok · Success", scheme.success))
        .child(status_chip(k, "warn · Warning", scheme.warning))
        .child(status_chip(k, "fail · Danger", scheme.danger))
        .child(status_chip(k, "note · Info", scheme.info));

    let types = col()
        .gap(space::XS)
        .child(type_row(k, "ui 13/20", k.ty.ui, "What did you just do? 14:05"))
        .child(type_row(k, "ui medium 13/20", k.ty.ui_medium, "Save · Try again · Open note"))
        .child(type_row(k, "caption 11", k.ty.small_medium, "synced · this device only"))
        .child(type_row(k, "mono 12/18", k.ty.mono, "Daily/2026/2026-03-09.md  $0.0026"))
        .child(type_row(k, "editor body 15/24", editor_text::BODY, "Paired with @alex on the retry fix."))
        .child(type_row(k, "editor H1 24/32", editor_text::HEADING_1, "Monday, Mar 9 2026"))
        .child(type_row(k, "editor H2 19/28", editor_text::HEADING_2, "Wrap-Up"));

    let scale = line().children(
        [
            ("xxs", space::XXS),
            ("xs", space::XS),
            ("sm", space::SM),
            ("md", space::MD),
            ("lg", space::LG),
            ("xl", space::XL),
            ("xxl", space::XXL),
        ]
        .map(|(name, size)| {
            col()
                .w(56.0)
                .gap(space::XS)
                .child(el().size(size, 16.0).fill(k.c.bg_accent))
                .child(label(k, format!("{name} {size}")))
        }),
    );

    let radii = line().children(
        [("xs", k.radius.xs), ("sm", k.radius.sm), ("md", k.radius.md), ("lg", k.radius.lg), ("xl", k.radius.xl)].map(
            |(name, r)| {
                col()
                    .gap(space::XS)
                    .child(el().size(64.0, 40.0).radius(r).fill(k.c.layer_02).border(1.0, k.c.border_strong))
                    .child(label(k, format!("{name} {r}")))
            },
        ),
    );

    col()
        .w_full()
        .gap(space::XL)
        .child(section(k, "Surfaces", surfaces))
        .child(section(k, "Text and lines", inks))
        .child(section(k, "Accent candidates", accents))
        .child(section(k, "Status", states))
        .child(section(k, "Type", types))
        .child(section(k, "Spacing", scale))
        .child(section(k, "Radius", radii))
}

fn button(name: &str, variant: ButtonVariant) -> Button {
    Button::new(name).variant(variant)
}

fn components(s: &State, k: &Kit, layer: &mut Vec<El>) -> El {
    let buttons = |size: ControlSize| {
        line()
            .child(button("Save", ButtonVariant::Contrast).control_size(size).build(k))
            .child(button("Copy text", ButtonVariant::Neutral).control_size(size).build(k))
            .child(button("Skip", ButtonVariant::Ghost).control_size(size).build(k))
            .child(button("Overwrite", ButtonVariant::Danger).control_size(size).build(k))
            .child(button("Focused", ButtonVariant::Neutral).control_size(size).state(Look::Focus).build(k))
            .child(button("Disabled", ButtonVariant::Contrast).control_size(size).disabled(true).build(k))
    };
    let button_block = col()
        .gap(space::SM)
        .child(line().child(label(k, "compact").w(80.0)).child(buttons(ControlSize::Regular)))
        .child(line().child(label(k, "standard").w(80.0)).child(buttons(ControlSize::Large)));

    let tabs = col()
        .gap(space::SM)
        .child(SegmentedControl::new(&TABS, Some(0)).label("Note type").fit().build(k))
        .child(SegmentedControl::new(&["Auto", "Light", "Dark"], Some(0)).label("Appearance").build(k));

    let inputs = line()
        .flex_wrap()
        .items_start()
        .child(TextInput::new(&s.empty).placeholder("What did you just do?").label("Empty").width(Some(300.0)).build(k))
        .child(TextInput::new(&s.filled).label("Focused").state(Look::Focus).width(Some(400.0)).build(k))
        .child(
            col().w(220.0).child(
                Field::new()
                    .label("End")
                    .error("End must be after start.")
                    .control(TextInput::new(&s.bad).label("End").invalid(true).width(Some(220.0)).build(k))
                    .build(k),
            ),
        )
        .child(
            col().w(300.0).child(
                Field::new()
                    .label("Every")
                    .control(
                        Select::new("every", &["30 min", "60 min", "90 min"])
                            .current(Some("60 min"))
                            .appearance(SelectAppearance::Field)
                            .build(k, layer)
                            .label("Every"),
                    )
                    .build(k),
            ),
        );

    let toggles = line()
        .flex_wrap()
        .items_start()
        .child(
            col()
                .gap(space::SM)
                .child(Switch::new(true).label("Check-ins").build(k))
                .child(Switch::new(false).label("Skip when idle").build(k)),
        )
        .child(
            col()
                .gap(space::SM)
                .child(Checkbox::new(true).label("Review PR #412").build(k))
                .child(Checkbox::new(false).label("Write rollback notes").build(k)),
        )
        .child(
            RadioGroup::new()
                .label("Escalation")
                .item(RadioItem::new("Ask me", true))
                .item(RadioItem::new("Never escalate", false))
                .build(k),
        );

    let marks = line()
        .flex_wrap()
        .child(Badge::new("synced").build(k))
        .child(Badge::new("this device").variant(BadgeVariant::Subtle).build(k))
        .child(Badge::new("generated").variant(BadgeVariant::Neutral).build(k))
        .child(Badge::new("Quality").variant(BadgeVariant::Warning).build(k))
        .child(Badge::new("Account").variant(BadgeVariant::Danger).build(k))
        .child(Keybind::new(&["Enter"]).build(k))
        .child(Keybind::new(&["Ctrl", "Alt", "N"]).build(k))
        .child(Keybind::new(&["⌘", "⏎"]).build(k));

    let progress = line()
        .child(ProgressCircle::new(0.9).size(24.0).color(k.c.bg_accent).label("118 seconds left").build(k))
        .child(body(k, "118"))
        .child(ProgressCircle::new(0.08).size(24.0).color(k.c.warning.icon).label("9 seconds left").build(k))
        .child(body(k, "9"))
        .child(Spinner::new().build(k))
        .child(muted(k, "Writing your briefing…"))
        .child(col().w(240.0).child(Progress::new(Some(0.42)).color(k.c.bg_accent).build(k)));

    let callouts = col()
        .w_full()
        .gap(space::SM)
        .child(
            Callout::warning()
                .title("Wrap-up needs attention")
                .description("Summary was missing \"Accomplishments\".")
                .build(k),
        )
        .child(Callout::danger().title("Couldn't save").description("Your text is still here.").build(k))
        .child(Callout::info().title("Changed on disk").description("Obsidian or sync changed this note.").build(k))
        .child(Callout::success().title("Already resolved on Laptop B").build(k));

    let lists = line()
        .items_start()
        .child(
            col()
                .w(360.0)
                .child(ListRow::new("Claude Code").build(k))
                .child(ListRow::new("Codex").build(k))
                .child(ListRow::new("OpenCode").build(k)),
        )
        .child(
            col()
                .w(360.0)
                .gap(space::SM)
                .child(Collapsible::new("Show details", false).build(k))
                .child(Toast::new("saved", "Saved to Log · 14:05").build(k)),
        );

    col()
        .w_full()
        .gap(space::XL)
        .child(section(k, "Buttons", button_block))
        .child(section(k, "Tabs and segmented choice", tabs))
        .child(section(k, "Fields", inputs))
        .child(section(k, "Switch, checkbox, radio", toggles))
        .child(section(k, "Badges and keycaps", marks))
        .child(section(k, "Countdown, spinner, progress", progress))
        .child(section(k, "Callouts", callouts))
        .child(section(k, "Rows, disclosure, toast", lists))
}

/// A surface at its real width, so density can be judged before the design gallery exists.
fn surface(k: &Kit, width: f32, content: El) -> El {
    k.elevate(col().w(width).radius(k.radius.xl).fill(k.c.bg_base).child(content), &k.elevation.overlay)
}

fn sample(s: &State, k: &Kit) -> El {
    let capture = col()
        .w_full()
        .padding(space::MD)
        .gap(space::MD)
        .child(row().w_full().justify_between().child(label(k, "Sample")).child(label(k, "Mon 9 Mar · 14:05")))
        .child(SegmentedControl::new(&TABS, Some(0)).label("Note type").fit().build(k))
        .child(
            TextInput::new(&s.filled)
                .label("Entry")
                .state(Look::Focus)
                .width(Some(window::CAPTURE.0 - 2.0 * space::MD))
                .build(k),
        )
        .child(
            row()
                .w_full()
                .justify_between()
                .center_y()
                .child(label(k, "Enter save · Shift+Enter new line · Esc close"))
                .child(Button::new("Save").variant(ButtonVariant::Contrast).build(k)),
        );

    let check_in = col()
        .w_full()
        .padding(space::MD)
        .gap(space::SM)
        .child(
            row().w_full().justify_between().center_y().child(label(k, "Check-in · Sample")).child(
                row()
                    .gap(space::XS)
                    .center_y()
                    .child(ProgressCircle::new(0.98).size(16.0).color(k.c.bg_accent).label("118 seconds left").build(k))
                    .child(label(k, "118")),
            ),
        )
        .child(body(k, "What have you been working on?"))
        .child(
            TextInput::new(&s.empty)
                .placeholder("Type here…")
                .label("Entry")
                .width(Some(window::CHECK_IN_WIDTH - 2.0 * space::MD))
                .build(k),
        )
        .child(
            row().w_full().justify_between().center_y().child(label(k, "Ctrl+Alt+N to type")).child(
                row()
                    .gap(space::SM)
                    .child(Button::new("Skip").variant(ButtonVariant::Ghost).build(k))
                    .child(Button::new("Save").variant(ButtonVariant::Contrast).build(k)),
            ),
        );

    col()
        .w_full()
        .gap(space::XL)
        .child(section(k, "Quick capture, 560 wide (CAP-02)", surface(k, window::CAPTURE.0, capture)))
        .child(section(k, "Check-in, 380 wide (CHK-01)", surface(k, window::CHECK_IN_WIDTH, check_in)))
}

fn view(s: &State, cx: &mut Cx<State>) -> El {
    let k = kit_with_accent(cx.system_dark(), s.accent);
    let mut layer = Vec::new();
    let content = match s.sheet {
        Sheet::Tokens => tokens(s, &k),
        Sheet::Components => components(s, &k, &mut layer),
        Sheet::Sample => sample(s, &k),
    };
    let page = col().w_full().h_full().padding(space::XL).fill(k.c.page).child(content);
    rune_kit::root(page, layer)
}

fn main() {
    rune::run(AppSpec {
        fonts: FONTS,
        families: FAMILIES,
        scenes: &[
            ("tokens", |s: &mut State| s.sheet = Sheet::Tokens),
            ("components", |s: &mut State| s.sheet = Sheet::Components),
            ("sample", |s: &mut State| s.sheet = Sheet::Sample),
        ],
        ..AppSpec::new("daily-tracker tokens", (900.0, 1100.0), State::default, view)
    });
}
