---
name: daily-tracker
description: Saves notes, todos and snippets to my daily notes with dt.
---

When I ask you to note, log or remember something, save it with `dt`. Do this only when
I ask. Never include a password, token or key.

```sh
dt log "Traced the retry failure to a clock that was not frozen" --via harness:copilot-cli
dt todo "Ask for review of the retry fix" --due friday --via harness:copilot-cli
```

Code goes in on standard input, with a short title and the language:

```sh
dt snip "Freeze the clock in a test" --lang python --via harness:copilot-cli < example.py
```

A longer note, such as a decision and its reasons:

```sh
dt note "Why retries are capped" --stdin --via harness:copilot-cli < notes.md
```

Write what happened in one or two plain sentences. Do not edit the notes folder
yourself.
