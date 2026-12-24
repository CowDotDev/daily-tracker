# Phase 0A findings

Checked 2026-12-21 on **Linux only** (Arch based, Hyprland/Wayland, x86_64). macOS,
Windows, X11, GNOME and Obsidian Sync are **not tested yet**.

"Source" means read in the code but not exercised. "Tested" means run.

## Copilot CLI (1.0.129)

| Question | Answer | How |
|---|---|---|
| Model ID | `claude-haiku-5.5` | tested |
| Rates per 1M tokens | input $0.10, cache read $0.01, **cache write $0.125**, output $0.50 (under 100K) | tested |
| Fixed overhead | about 4,100 input tokens per call, even with tools off (about $0.0003) | tested |
| Where usage appears | `--usage-output-file F`: tokens per model, plus actual cost in `totalNanoAiu` (1e9 = 1 credit = $0.01) | tested |
| Large prompts | piped stdin with no `-p` works; 158 KB arrived whole | tested |
| Tools off | `--available-tools=` (empty) leaves 0 tools | tested |
| Separate state | `COPILOT_HOME=<dir>` works and stays signed in on Linux, **not on macOS** (below) | tested |
| From a systemd user unit | works | tested |
| Reasoning effort | `none` is rejected for Haiku 5.5; `low` works; default is `medium` | tested |

Invocation that worked, with the prompt on stdin:

```sh
copilot -s --model claude-haiku-5.5 --available-tools= --no-custom-instructions \
  --disable-builtin-mcps --no-ask-user --no-auto-update --sync-session=off \
  --reasoning-effort low --usage-output-file usage.json < prompt.txt
```

`--output-format json` gives JSONL; the answer is in `assistant.message` → `data.content`.

Checked 2026-12-22, when the layer was built (Linux):

| Question | Answer | How |
|---|---|---|
| `--context default` with Haiku 5.5 | accepted | tested |
| Reported cost against the price table | equal to the last digit | tested |
| Signed out | exit 1, stderr `Error: No authentication information found.`; a usage file with nothing used | tested |
| Unknown model | exit 1, stderr `Execution failed: Model "…" is not available.` | tested |
| No network | exit 1, stderr `Error: Failed to load models`, then `[ECONNREFUSED]` | tested (dead proxy) |
| Out of AI credits, rate limited | **not seen**; dt matches `quota`, `credits`, `402`, `429`, `rate limit` | guess |
| Sonnet 5.5 (escalation) | ID `claude-sonnet-5.5` **not tried**; $2 in, $0.10 cached, $2.50 cache write, $10 out | docs |

Checked 2026-12-23 (macOS):

| Question | Answer | How |
|---|---|---|
| A new `COPILOT_HOME` after `/login` | signed out; `copilot login` with that `COPILOT_HOME` fixes it | tested |
| Why | `config.json` there records no account (`lastLoggedInUser`, `loggedInUsers`: host and login). The token is in the keychain. dt copies the account, never the token | public sources, not tried |
| Without a keychain | the token is in `config.json` (`copilotTokens`), so dt's folder needs its own `copilot login` | public sources, not tried |

Open: the rates above 100K tokens; which account a signed-out CLI falls back to;
sign-in from an app or scheduler on macOS and Windows.

## Rune (rev `60d759920641effbc580b39a77be900006885b4f`, Rust 1.99.1)

| Item | Finding | How |
|---|---|---|
| Builds on Linux | `hello`, `overlay`, `settings`, `kit-gallery` build with no extra `-dev` packages | tested |
| Headless render | `--snap` works with no display server | tested |
| Release builds | `--snap` and other agent flags need the **`tooling`** feature; without it a release binary ignores them and opens a window | tested |
| Light/dark | `cx.system_dark()`; on Linux it follows the XDG portal's `SettingChanged` and redraws ordinary windows. A **visible overlay is not redrawn**, and the tray is not told the bar's colour, so the app also reads the portal itself (every 10 s) | tested |
| Global hotkey on Wayland | registers through the XDG GlobalShortcuts portal. Hyprland assigns no key itself: a compositor bind with the `global` dispatcher to `<app id>:<shortcut id>` is needed. A physical key press then opened the app's card | tested |
| Portal app ID | needs `rune::set_app_id`, **and** a launch from the app's own desktop entry. Started from inside another app, it registered under that app's ID | tested |
| Stale hotkey entries | the Hyprland portal still listed a shortcut after the app that registered it had quit | tested |
| Overlay | layer-shell surface, bottom-right; showing it does not move focus | tested |
| Keyboard focus | with `KeyPolicy::Exclusive`, showing alone takes no keys; after the hotkey, `request_keys` let typing and Return work without a click | tested by hand |
| Clicking an overlay | with `KeyPolicy::Exclusive`, a click focuses the field but gives no keys. The app calls `request_keys` when the field is pressed (`on_any_press`; `on_press` never fires, the field takes the press) | tested (headless compositor) |
| Tray | item registers; its menu works | tested |
| Notifications | posts and appears. The click callback fires when the notification daemon invokes the default action. One click by hand was **not** recorded (cause unknown). `available()` is false right after `register` (probe still running) | tested |
| Single instance | a second launch forwards its arguments to the first | tested |
| Quit quirk | a windowless app that quits within 5 s of a forwarded launch is started again. Delay a remote "quit" past that | tested |
| Login item | provided (`login_item`) | source |
| Idle detection | **not provided**; needs our own code per OS (see below) | source |

Still to do: a mouse click on a notification.

## App and `dt` communication (`interprocess` 2.4.11)

Rune's single instance only forwards a second launch's arguments; nothing comes back.
The plan's version handshake needs its own socket, which worked beside a stdlib Python
client.

| Item | Finding | How |
|---|---|---|
| Round trip | JSON line in, JSON line out; median 0.03 ms | tested (Linux) |
| Starting a fresh Python client | median 15 ms with the standard library only; a real `dt` with its imports will be slower | tested |
| Stale socket | a killed server leaves the file. Connect to it first, delete only if nothing answers. The crate's `try_overwrite` would evict a **running** server, so do not use it | tested |
| Second server | refused; the first keeps working | tested |
| Silent client | one thread per connection keeps others unblocked | tested |
| Permissions | the socket file is mode 755 (only the owner can connect on Linux); keep it in a private folder | tested |
| Windows named pipe | same Rust code should work; the Python client opens the pipe as a file and has **no timeout** there | not tested |
| macOS socket path | limited to 104 bytes; the check script reports whether ours fits | not tested |

## Idle detection

| OS | Way | How |
|---|---|---|
| Wayland | `ext-idle-notify-v1`, from a small client on `wayland-client` (no window). Hyprland has version 2 | tested |
| macOS | `CGEventSourceSecondsSinceLastEventType` | not tested |
| Windows | `GetLastInputInfo` | not tested |
| X11 | XScreenSaver extension | not tested |

- On Wayland use `get_input_idle_notification` (version 2). The older
  `get_idle_notification` respects idle inhibitors: with windows blocking idle, it
  never fired while the input-only one did. Input-only also matches what macOS and
  Windows report.
- Wayland sends events, it cannot be asked "how long". A running program has to
  subscribe in advance, so the app must hold this, not a one-off `dt` call.
- Not yet seen: the `resumed` event (there was no input during the runs).

## Checks for macOS and Windows

[os-checks.md](os-checks.md) describes `scripts/probe_os.py`. Run on Linux only so far;
its macOS and Windows code has **not run**.

## Deferred

Obsidian Sync across two devices: to be checked later. The app only reads and writes the
vault, and Sync keeps devices consistent; §14's merge behaviour stays unverified.

## Editor feasibility

| Item | Finding | How |
|---|---|---|
| Hidden markers | `.conceal(ranges)` on a text field hides bytes without changing the text; caret and clicks skip them | tested (render), source (caret) |
| CRLF | insert, undo and redo keep `\r\n` | tested |
| Undo/redo | built in | tested |
| 2,000-line note | first frame 7.5 ms; edit plus frame median 1.2 ms, p95 1.8 ms (headless, CPU side) | tested |
| Mouse selection and typing across hidden markers | works; markers reappear on the caret line | tested |
| Bold, headings, links, tags | styled with `.decorations(spans)`; concealing alone adds no styling | tested |
| Inline code | monospace span with a background chip | tested (render) |
| Code blocks | built in: per-line `Block::Code` gives a full-width background. The Markdown text is unchanged | tested |
| Keys in code blocks | on an empty code line Rune turns Enter or Backspace into "leave the block". With Markdown as the truth the app must handle both keys itself (`on_input_key`) | unit tests; editor then reported good by hand |
| Code syntax colours | `rune-highlights` colours a fenced block from its language tag (tried with Python, dark only). MIT and Apache-2.0 | tested (render) |
| Compose-key accents | work | tested by hand |
| IME (CJK) | Wayland `text-input-v3`, macOS, Windows bridges exist | source |

**Decision:** take the top rung of the plan's fallback ladder, hidden
markers. The app, not Rune, decides what kind of line each one is, so Rune's rich-text
key rules need checking and overriding (Tab and Shift+Tab included). Still to check:
CJK IME composition, Light theme colours and on-screen typing latency.

## Agent session stores

Formats are in [formats.md](formats.md). Two rules matter for cost reports:

- **Claude Code** writes one line per content block and repeats the same `usage` on
  each. Count once per `message.id`, or totals inflate (about 2.5 times in our sample).
- **Codex**: sum `token_usage_record.usage`. Summing `token_count` events can
  double-count.

| Agent | Status |
|---|---|
| Codex, Claude Code, OpenCode, Copilot CLI | format read from real local data; adapter run on it (counts only) |
| Gemini CLI | adapter built from its source; no real log read |
| Antigravity CLI | format read from real local data; adapter run on it (counts only) |
| Antigravity desktop app and IDE | assumed to write what the CLI does; not seen |
| Desktop apps and IDE surfaces | Claude Code desktop and Copilot in VS Code seen; the others not checked |

Running the adapters on real logs found three that missed replies, commands or edits
that their synthetic tests had not shown (Antigravity, OpenCode 2.6, Copilot patches).
The tests use synthetic logs in the shapes seen. A 1 GB Codex log was read with
about 70 MB of peak memory for the whole Python process (Linux, 2026-12-22).

## Licences

- Rune (including `rune-notify`): MIT, with its bundled assets listed in its `THIRD_PARTY_NOTICES.md` (includes
  OFL fonts and BSD cursor images, which our notices must carry).
- Rust crates reachable from `rune`, `rune-kit`, `rune-notify` (88): all permissive
  (MIT, Apache-2.0, Zlib, BSD-3-Clause, OFL-1.1, Unicode-3.0). No copyleft.
- `rune-highlights` (MIT and Apache-2.0), `interprocess` (0BSD or Apache-2.0),
  `serde_json`, `wayland-client` and `wayland-protocols`, with their dependencies:
  permissive.
- Python, everything in `uv.lock` (checked 2026-12-21, from package metadata): all
  permissive, no copyleft.
  - MIT: annotated-doc, annotated-types, attrs, filelock, holidays, jsonschema,
    jsonschema-specifications, markdown-it-py, mdurl, platformdirs, pydantic,
    pydantic-core, referencing, rich, rpds-py, ruamel.yaml, typer, typing-inspection,
    tzlocal.
  - Other: pygments (BSD-2-Clause), python-dateutil and colorama (BSD-3-Clause),
    shellingham (ISC), typing-extensions (PSF-2.0), tzdata (Apache-2.0).
- Added for the updater (checked 2026-12-22, `sigstore` 4.6.0 and its dependencies), all
  permissive: sigstore, sigstore-models, sigstore-rekor-types, id, rfc3161-client,
  rfc8785 (Apache-2.0); tuf (Apache-2.0 or MIT); cryptography (Apache-2.0 or BSD);
  securesystemslib, pyjwt, urllib3 (MIT); cffi (MIT-0); idna, pycparser (BSD-3-Clause);
  dnspython (ISC); email-validator (Unlicense).
- ruamel.yaml replaces the planned PyYAML and python-frontmatter: PyYAML reads YAML
  1.1 (`10:00` becomes 600, `NO` becomes false) and drops comments on rewrite.
- Added for the editor (checked 2026-12-22): pulldown-cmark 0.13.6 (MIT), htmd 0.8.1
  (Apache-2.0) and rune-fs-watch (MIT), with their dependencies. All permissive; `ego-tree`,
  under htmd, is ISC, which is why `deny.toml` now allows it. `rune-fs-watch`, at Rune's own
  revision, takes the place of the planned `notify` crate and watches the note's folder, so
  that a file replaced by rename is still seen.
- The app binary carries its crates' licences and Rune's notices
  (`scripts/third_party_notices.py`); CI checks them with `cargo-deny`.

## Plan changes (approved 2026-12-21)

1. §8.2, `pricing.yaml`: add a cache-write rate. Prefer the cost Copilot reports, and
   use the price table only for estimates.
2. §8.1: send prompts on stdin, never as a `-p` argument (Windows limits a command
   line to 32,767 characters).
3. §8.1: give tracker calls their own `COPILOT_HOME`, which keeps them out of your
   session history and out of the chat summary. Confirm on macOS and Windows first.
4. §12.8 and §16.3: enable Rune's `tooling` feature for the design gallery and
   snapshot tests.
5. §12.2: on Wayland, register through the GlobalShortcuts portal and have `dt doctor`
   print the compositor bind. Ship a desktop entry and launch the app through it.
6. §12.7: `platform/appearance.rs` is probably unnecessary on Linux. (Phase 4 found it is
   needed after all, for overlays and the tray.)
7. §9.1: the app measures idle time and passes it to `dt due`. Where only a fallback
   scheduler is running, skip the idle rule.
8. §12.6: keep the app's own socket beside Rune's single instance, with the stale-socket
   rule above. Give the Windows pipe client a timeout and restrict who can write to the
   pipe (both still to be designed).
9. Phase 0A: move the two-device Obsidian Sync test out of the "done" criteria.
10. The macOS and Windows checks do not block Phase 1.
