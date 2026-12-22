# Agent helpers

Optional files that let a coding agent **write into your notes** when you ask it to, and
**answer questions from them** (`dt context` hands the agent the notes; `dt` makes no
model call of its own for that). They are separate from the Agent Chat Summary, which only reads each agent's logs: you
do not need any of these for the summary. `dt` must be installed and set up.

Copy what you use. `dt` never installs them and never edits an agent's files.

| Agent | File here | Put it at (for all projects) |
|---|---|---|
| Claude Code | `claude-code/dt-note/SKILL.md` | `~/.claude/skills/dt-note/SKILL.md` |
| OpenCode | `opencode/note.md` | `~/.config/opencode/commands/note.md` |
| OpenCode | `opencode/recall.md` | `~/.config/opencode/commands/recall.md` |
| GitHub Copilot CLI | `copilot-cli/daily-tracker.agent.md` | `~/.copilot/agents/daily-tracker.agent.md` |
| Codex | the text of `notes.md` | add to `~/.codex/AGENTS.md` |
| Gemini CLI | the text of `notes.md` | add to `~/.gemini/GEMINI.md` |
| Antigravity | the text of `notes.md` | add to `~/.gemini/GEMINI.md` |

In the text you copy from `notes.md`, replace `<agent>` with `codex`, `gemini-cli` or
`antigravity`: it records who wrote each note. The paths are from each agent's own
documentation and have not all been tried.

A project can have its own copy instead (`.claude/skills/`, `.opencode/commands/`,
`.github/agents/`, or `AGENTS.md`).
