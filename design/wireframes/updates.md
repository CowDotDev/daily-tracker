# Updates (UPD)

480 × 420 native window, standard density, opened from the tray or Settings.

## UPD-01 · Available

```text
┌─ Update — daily-tracker ───────────────────────────────────┐
│ Version 0.5.0 is available                  you have 0.4.2 │
├────────────────────────────────────────────────────────────┤
│ What's new                                                 │
│ - Snippet language picker                                  │
│ - Wrap-up retries reuse agent summaries                    │
│ - Fix: check-ins after sleep                               │
│                                                  (scrolls) │
├────────────────────────────────────────────────────────────┤
│ [ Skip this version ]  [ Tomorrow ]         [ Update now ] │
└────────────────────────────────────────────────────────────┘
```

## UPD-02 · Available, upgrades the vault

```text
┌─ Update — daily-tracker ───────────────────────────────────┐
│ Version 0.6.0 is available                  you have 0.5.0 │
├────────────────────────────────────────────────────────────┤
│ (!) This update upgrades your vault format. Other devices  │
│     using this vault will need to update too.              │
│     You can't roll back past it.                           │
│ What's new                                                 │
│ - …                                                        │
├────────────────────────────────────────────────────────────┤
│ [ Skip this version ]  [ Tomorrow ]         [ Update now ] │
└────────────────────────────────────────────────────────────┘
```

## UPD-03 · Downloading

```text
┌─ Update — daily-tracker ───────────────────────────────────┐
│ Updating to 0.5.0                                          │
├────────────────────────────────────────────────────────────┤
│ ✓ Waited for a safe moment                                 │
│ o Downloading        [=========>            ]  8 of 19 MB  │
│   Checking                                                 │
│   Installing                                               │
│   Restarting                                               │
├────────────────────────────────────────────────────────────┤
│                                                 [ Cancel ] │
└────────────────────────────────────────────────────────────┘
```

**Cancel** is available until installing starts. "Waiting: the editor has unsaved
changes" holds the first step.

## UPD-04 · Updated

```text
┌─ Update — daily-tracker ───────────────────────────────────┐
│ ✓ Updated to 0.5.0                                         │
├────────────────────────────────────────────────────────────┤
│ What's new                                                 │
│ - Snippet language picker                                  │
│ - …                                                        │
├────────────────────────────────────────────────────────────┤
│                                                  [ Close ] │
└────────────────────────────────────────────────────────────┘
```

Also a toast after restart: "Updated to v0.5.0 · What's new".

## UPD-05 · Rolled back

```text
┌─ Update — daily-tracker ───────────────────────────────────┐
│ (!) Update failed. You're back on 0.4.2.                   │
├────────────────────────────────────────────────────────────┤
│ 0.5.0 didn't pass its health check:                        │
│ the app and dt couldn't connect.                           │
│ Your notes and settings weren't changed.                   │
├────────────────────────────────────────────────────────────┤
│ [ View log ]                      [ Close ]  [ Try again ] │
└────────────────────────────────────────────────────────────┘
```

A refused download reads "0.5.0 couldn't be verified, so it wasn't installed."

## UPD-06 · Update required

```text
┌─ Update required — daily-tracker ──────────────────────────┐
│ Your vault was upgraded by Laptop B.                       │
├────────────────────────────────────────────────────────────┤
│ This device is read-only until it updates.                 │
│ 2 captured entries are queued and will be written after.   │
├────────────────────────────────────────────────────────────┤
│ [ Later ]                                   [ Update now ] │
└────────────────────────────────────────────────────────────┘
```

The same window covers an app and `dt` version mismatch: "The app and dt don't match.
Update to continue."

## UPD-07 · Checkout mode, can't update

```text
┌─ Update — daily-tracker ───────────────────────────────────┐
│ 3 new commits on main                                      │
├────────────────────────────────────────────────────────────┤
│ (!) The checkout has uncommitted changes, so nothing was   │
│     pulled. Commit or set them aside, then try again.      │
├────────────────────────────────────────────────────────────┤
│ [ View log ]                      [ Close ]  [ Try again ] │
└────────────────────────────────────────────────────────────┘
```

A diverged branch reads "main has diverged from upstream".
