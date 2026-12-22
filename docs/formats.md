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

Tool-call events were not seen (the sample sessions had tools off).
