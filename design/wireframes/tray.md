# Tray menu (TRAY)

A native OS menu (`App::tray`), so only its items, order and words are designed. The OS
draws it in Light and Dark.

## TRAY-01 · Normal

```text
┌────────────────────────────────────────────┐
│ Sample                                     │
├────────────────────────────────────────────┤
│ Quick capture                   Ctrl+Alt+N │
│ New note…                                  │
│ New snippet…                               │
│ New meeting…                               │
├────────────────────────────────────────────┤
│ Edit today's note                          │
│ Open today in Obsidian                     │
│ Open todos (3)                           ▸ │
├────────────────────────────────────────────┤
│ Plan my day                                │
│ Wrap up                                    │
│ Regenerate                               ▸ │
│ Pause check-ins                          ▸ │
├────────────────────────────────────────────┤
│ Today: 7 entries · $0.0041                 │
│ Settings…                                  │
│ Quit                                       │
└────────────────────────────────────────────┘
```

- The first line is the vault name, disabled. A vault switcher takes this place later.
- "Today: …" is disabled text, not an action.
- The hotkey is shown only where the app registered it.

### Submenus

```text
┌────────────────────────────────────────────┐
│ Open todos (3)                             │
├────────────────────────────────────────────┤
│ Review PR #412                 due today   │
│ Write rollback notes for web-shop          │
│ Reply to @alex about DEMO-142     2 days   │
├────────────────────────────────────────────┤
│ Edit today's note                          │
└────────────────────────────────────────────┘
```

```text
┌────────────────────────────────────────────┐
│ Regenerate                                 │
├────────────────────────────────────────────┤
│ Briefing                                   │
│ Standup                                    │
│ Agent Chat Summary                         │
│ Wrap-Up                                    │
│ Weekly                                     │
└────────────────────────────────────────────┘
```

```text
┌────────────────────────────────────────────┐
│ Pause check-ins                            │
├────────────────────────────────────────────┤
│ For 1 hour                                 │
│ For the rest of today                      │
└────────────────────────────────────────────┘
```

- Choosing a todo ticks it (`dt todo done`), with a toast and no confirmation.
- Items for other people are not listed.

## TRAY-02 · Needs attention

```text
┌────────────────────────────────────────────┐
│ Sample                                     │
├────────────────────────────────────────────┤
│ Needs attention (2)                      ▸ │
├────────────────────────────────────────────┤
│ Quick capture                   Ctrl+Alt+N │
│ New note…                                  │
│ …                             (as TRAY-01) │
└────────────────────────────────────────────┘
```

```text
┌────────────────────────────────────────────┐
│ Needs attention                            │
├────────────────────────────────────────────┤
│ Wrap-up · Mon 9 Mar                        │
│ Agent Chat Summary · Fri 6 Mar             │
└────────────────────────────────────────────┘
```

- The attention item sits directly under the vault name. Each entry opens ISS-01.

## TRAY-03 · Update available

```text
┌────────────────────────────────────────────┐
│ …                             (as TRAY-01) │
├────────────────────────────────────────────┤
│ Update available: v0.5.0                 ▸ │
├────────────────────────────────────────────┤
│ Today: 7 entries · $0.0041                 │
│ Settings…                                  │
│ Quit                                       │
└────────────────────────────────────────────┘
```

```text
┌────────────────────────────────────────────┐
│ Update available: v0.5.0                   │
├────────────────────────────────────────────┤
│ What's new…                                │
│ Update now                                 │
├────────────────────────────────────────────┤
│ Skip this version                          │
│ Remind me tomorrow                         │
└────────────────────────────────────────────┘
```

Checkout (dev) mode replaces the submenu:

```text
┌────────────────────────────────────────────┐
│ 3 new commits on main                      │
├────────────────────────────────────────────┤
│ Update                                     │
│ View log                                   │
│ Reload from checkout                       │
└────────────────────────────────────────────┘
```

After an update, one item reads **Updated to v0.5.0 · What's new** until opened.

## TRAY-04 · Paused

```text
┌────────────────────────────────────────────┐
│ Sample                                     │
│ Check-ins paused until 15:10               │
│ Resume check-ins                           │
├────────────────────────────────────────────┤
│ Quick capture                   Ctrl+Alt+N │
│ …                             (as TRAY-01) │
└────────────────────────────────────────────┘
```

- While paused, **Resume check-ins** replaces the Pause submenu and moves to the top.
- "Paused for today" when paused for the rest of the day.

## TRAY-05 · Windowed fallback (no tray host)

A small native window with the same actions, used when nothing can show a tray icon.

```text
┌─ daily-tracker — Sample ───────────────────┐
│ No system tray found, so here is a window. │
├────────────────────────────────────────────┤
│ [ Quick capture ]        [ Plan my day ]   │
│ [ Wrap up ]              [ Today's note ]  │
├────────────────────────────────────────────┤
│ New…  ▾      Regenerate ▾      Pause ▾     │
│ Open todos (3)                           ▸ │
│ (!) Needs attention (1)                  ▸ │
├────────────────────────────────────────────┤
│ 7 entries · $0.0041           [ Settings ] │
└────────────────────────────────────────────┘
```

- Closing it quits the app after asking: "Quit? Check-ins stop until you reopen."

## TRAY-06 · Tray icon states

| State | Icon | Badge |
|---|---|---|
| Normal | outline glyph | none |
| Plan or wrap-up done | outline glyph | small neutral dot, bottom right |
| Needs attention | outline glyph | larger red dot, **top right** |
| Paused | glyph at 40% | none |
| Update available | unchanged | none (menu item only) |

Position tells "done" from "attention" without colour. macOS uses a template image,
except while attention is needed, when a full-colour image keeps the dot red.
