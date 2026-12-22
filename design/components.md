# Components

What each surface is built from. Everything is a `rune-kit` component themed by
`themes/daily-tracker`; nothing is forked or patched. A custom piece needs an entry under
"Custom pieces" and the owner's yes before it is built.

The [screen gallery](screens/index.md) draws every surface from these, Light and Dark.

## By surface

| Surface | Components | Frames |
|---|---|---|
| Tray menu | native OS menu (`App::tray`), not drawn by us | TRAY |
| Quick capture | `SegmentedControl` (fitted to the panel), `TextInput`, `TextArea`, `Select` (field look), `Menu` (language list), `Button`, `Toast`, `Callout` | CAP |
| Check-in | `TextInput`, `ProgressCircle` with the seconds beside it, `Spinner`, `Button`, `Callout`, `Toast` | CHK |
| Settings | `Sidebar` and `SidebarRow`, `Table`, `Switch`, `Select` (field look), `SegmentedControl`, `RadioGroup`, `Checkbox`, `ShortcutRecorder`, `Keybind`, `TextInput`, `Badge`, `Button`, `Callout` | SET |
| Issue panel | `Badge`, `Collapsible`, `Progress`, `Spinner`, `Button`, `Toast` | ISS |
| Updates | `Callout`, `Markdown`, `Progress`, `Spinner`, `Button` | UPD |
| Editor | text input with spans, concealed ranges and line fills; `SyntaxTheme`; `Select`, `Badge`, `Popover`, `Menu`, `Callout`, `Button` | EDT |
| First run | `TextInput`, `RadioGroup`, `ShortcutRecorder`, `Spinner`, `Collapsible`, `Button` | RUN |

`Combobox` is planned for the snippet language list. The gallery draws a `Menu`, because a
still can't open a combobox.

## How to use them

| Rule | Detail |
|---|---|
| Primary action | `ButtonVariant::Contrast`, filled with the accent. One per surface. |
| Destructive action | `ButtonVariant::Danger`: danger ink on a neutral button. |
| Density | compact (`ControlSize::Regular`) in capture and check-in; standard (`Large`) elsewhere. |
| Capture tabs | `SegmentedControl::fit()`. The default width cuts the six labels. |
| Choice fields | `Select` with `SelectAppearance::Field`, so it lines up with text fields. |
| Names for screen readers | a `Switch`, `Checkbox` or `Select` without a visible label gets `.label()`. |
| Status | colour plus a word or icon, never colour alone. |

## Custom pieces

None proposed. These are compositions, not new components:

| Piece | Made of |
|---|---|
| Capture and check-in panel | a column, lifted with `Kit::elevate` |
| Countdown | `ProgressCircle` and a number |
| `#tag` pills | text decorations (EDT-01) |
| Live preview | text decorations, as proven in the Phase 0A spike (EDT-01 to EDT-03) |
