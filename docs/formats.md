# Agent session formats

Shapes only, for `gen_fixtures.py` and the adapters. These are not public APIs.
Read on Linux, 2026-12-21. `~` is the user's home folder.

## Codex (`codex-tui`, CLI 0.166.0 in the sample)

`~/.codex/sessions/YYYY/MM/DD/rollout-<local time>-<uuid>.jsonl`. Every line has
`timestamp`, `ordinal`, `type`, `payload`.

| `type` | Useful `payload` fields |
|---|---|
| `session_meta` (first line) | `id`, `session_id`, `cwd`, `timestamp`, `originator`, `source`, `cli_version`, `model_provider`, `parent_thread_id` and `source.subagent` for subagents |
| `turn_context` | `cwd`, `effort`, `collaboration_mode.settings.model` |
| `response_item` / `message` | `role` (`user`, `assistant`, `developer`), `content[].text` |
| `response_item` / `custom_tool_call` | `name`, `input`, `call_id` |
| `event_msg` / `item_completed` | `item.command[]`, `item.cwd`, `item.exit_code` |
| `event_msg` / `task_complete` | `last_agent_message`, `duration_ms` |
| `token_usage_record` | `usage`, `turn_token_usage`, `thread_token_usage` (cumulative) with `input_tokens`, `cached_input_tokens`, `cache_write_input_tokens`, `output_tokens`, `reasoning_output_tokens`, `total_tokens` |

## Claude Code (2.1.354)

`~/.claude/projects/<encoded cwd>/<session>.jsonl`. Titles: `custom-title` lines
(`customTitle`). A `relocated` line (`relocatedCwd`) means the folder changed.

- `user` and `assistant` lines: `cwd`, `timestamp`, `gitBranch`, `entrypoint`,
  `isSidechain`, `message.role`, `message.content` (string or blocks).
- `assistant` also: `message.id`, `message.model`, `message.usage` with
  `input_tokens`, `output_tokens`, `cache_creation_input_tokens`,
  `cache_read_input_tokens`.
- Skip `isMeta` user lines. Many other line types are bookkeeping.
- **`usage` repeats on every line of one message.** Count once per `message.id`.

## OpenCode (database written by 2.2.7)

`~/.local/share/opencode/opencode.db` (SQLite, open with `mode=ro`).

- `session_v2`: `id`, `parent_id` (subagents), `directory`, `title`, `model` (JSON:
  `id`, `providerID`, `variant`), `version`, `cost`, `tokens_input`, `tokens_output`,
  `tokens_reasoning`, `tokens_cache_read`, `tokens_cache_write`, `time_created`,
  `time_updated`.
- `session_message`: `session_id`, `type`, `seq`, `time_created`, `data` (JSON).
  Types: `user` (`text`), `assistant` (`content[]`, `model`, `tokens`, `cost`,
  `finish`, `time`), `synthetic`, `system`, `idle`, `agent-switched`,
  `model-switched`.
- Times are integer epoch values.
- From 2.6 (seen with 2.6.6) an answer's `content` is empty and its parts are rows of
  `session_part` (`message_id`, `session_id`, `ordinal`, `type`, `call_id`, `data`).
  Types: `text`, `reasoning`, `tool` (`name`, `state.input`: `shell` has `command`,
  `patch` has `patchText`).

## Copilot CLI (1.0.129)

`~/.copilot/session-state/<uuid>/` with `workspace.yaml` (`id`, `cwd`, `client_name`,
`name`, `created_at`, `updated_at`) and `events.jsonl` (`id`, `parentId`,
`timestamp`, `type`, `data`).

| `type` | Useful `data` fields |
|---|---|
| `session.start` | `context.cwd`, `copilotVersion`, `selectedModel` |
| `user.message` | `content` |
| `assistant.message` | `content`, `model`, `outputTokens` |
| `session.usage_record` | `usage`: `cacheReadTokens`, `cacheWriteTokens`, `copilotUsage.tokenDetails[]` (rates), `copilotUsage.totalNanoAiu` |
| `session.shutdown` | `accountingSnapshot`: totals per model |

Seen on 2026-12-22: `tool.execution_start` has `toolName` and `arguments`. `bash`
gets an object with `command`; `apply_patch` gets the patch itself as one string. The
agent in VS Code writes the same files with `client_name: vscode-agent-host`. A chat
there with no folder open gets `~/.copilot/chats/<uuid>` as its `cwd`.

## What the adapters assume beyond the above

Not seen in a real log, so each may need a fix once one is read:

- Codex: titles come from `~/.codex/session_index.jsonl` (`id`, `thread_name`); the
  `originator` of the desktop app and the IDE extension contain `desktop` / `app` and
  `vscode` / `jetbrains` / `xcode` / `cursor` / `_ide`.
- Claude Code: `entrypoint` `claude-desktop` is the desktop Code tab (seen) and
  `claude-vscode` and the like are IDE extensions (not seen). Desktop titles come from
  the Claude app's `claude-code-sessions/**/*.json` (`cliSessionId`, `title`).
- Copilot: each `session.usage_record` is one request's usage, not a running total; the
  `client_name` of the desktop app contains `app` or `desktop`.

## Gemini CLI (from the source of `google-gemini/gemini-cli`, 2026-12-22; no log seen)

`~/.gemini/tmp/<project>/chats/session-<time>-<id>.jsonl`, or `.json` from older
versions; subagents in `chats/<parent id>/<id>.jsonl`. `GEMINI_CLI_HOME` moves the home
folder that `.gemini` is in.

- First line: `sessionId`, `projectHash`, `startTime`, `lastUpdated`, `kind`, `summary`.
- Messages: `id`, `timestamp`, `type` (`user`, `gemini`, `info`, …), `content`,
  `displayContent`, `model`, `tokens` (`input` including `cached`, `output`, `thoughts`,
  `tool`), `toolCalls[].name` / `.args`. A message is written again when it changes.
- Updates: `$set` (`summary`), `$patch` (`updates`, `removeIds`), `$rewindTo`.
- The working folder: `.project_root` in the project folder, or `projects.json`
  (`projects`: path to folder name); `projectHash` is the SHA-256 of the path.
- The first messages can be injected context (`<session_context>`,
  `<environment_context>`), which is skipped.

## Antigravity (CLI logs read on 2026-12-22; desktop app and IDE not seen)

`~/.gemini/antigravity` (desktop), `antigravity-ide` and `antigravity-cli`:

- `brain/<conversation>/.system_generated/logs/transcript_full.jsonl`, with the same
  steps in `chunks/transcript_full/*.jsonl`. `transcript.jsonl` beside it shortens long
  values (`truncated_fields`) and stores each tool argument as JSON text.
- Each line: `step_index`, `source`, `type`, `status`, `created_at`.
  `USER_EXPLICIT` / `USER_INPUT` has `content`, with what you typed inside
  `<USER_REQUEST>` and other tags beside it. `MODEL` / `PLANNER_RESPONSE` has
  `content`, `model`, `tool_calls[]` (`name`, `args`), `input_tokens` (without the
  cached ones), `cache_read_tokens`, `output_tokens`. `GENERIC` lines are tool results.
- Tools seen: `run_command` (`CommandLine`), `write_file` (`Path`), `search_web`. The
  other edit tool names the adapter knows are from descriptions.
- `history.jsonl`: `display`, `timestamp`, `workspace`, `conversationId`, and
  `type: slash_command` for commands, which are not turns.
- `annotations/<conversation>.pbtxt`: `title: "…"`.
- `brain/<conversation>/*.md`: the agent's task, plan and walkthrough, when it writes them.
- `conversations/*.db`: not decoded.
- The model name seen (`gemini-helium-medium`) has no published price, so its usage is
  counted in tokens and left unpriced.
