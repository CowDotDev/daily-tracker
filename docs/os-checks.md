# OS checks (macOS and Windows)

`scripts/probe_os.py` answers the Phase 0A questions that need each operating system.
It uses only the Python standard library. Run it from a copy of this repository:

```sh
uv run scripts/probe_os.py
```

It takes a few seconds. When it asks, leave the keyboard and mouse alone for 3 seconds.
Read the JSON it prints, then paste it back.

## What it does

- Asks tools for their version (`uv`, `git`, `rg`, `copilot`, `cargo`, `rustc`).
- Counts files by type in the usual coding-agent folders. It does not open them, and
  reports no names.
- Reads the light/dark setting and the time since your last input.
- On macOS, reports whether Gatekeeper is on and whether the Mac is managed.
- Tries a local socket (macOS) or named pipe (Windows), and a few file-system cases.
- Writes only in a temporary folder that it then removes.

## Optional

| Flag | What it adds |
|---|---|
| `--llm` | One small Copilot call with a separate `COPILOT_HOME`. It is billed to whichever account Copilot is signed in to, so think twice on a work computer. |
| `--obsidian-dir FOLDER` | Creates a throwaway note, asks you to open it in Obsidian, replaces it 50 times, then deletes it. Use a scratch vault. |

## Not covered

Building the Rune app on macOS or Windows: tray, hotkey, overlay, notifications and
start-at-login there are still unchecked.
