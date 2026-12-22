# Reading another agent's logs

`dt` reads six agents out of the box: Claude Code, Codex, GitHub Copilot, OpenCode,
Gemini CLI and Antigravity. For another one that writes JSON or JSONL logs, a short
YAML **spec** is enough. For anything else, write a plugin.

Both are kept on this device only, in your config folder under `harnesses/`. Nothing
that syncs can add code or point `dt` at a folder.

## A spec

```yaml
id: example-agent            # also the file's name once added
name: Example Agent
format: jsonl                # or json
files: "*.jsonl"             # which files under the folders below are logs
surface: cli                 # cli, desktop or ide
paths:                       # a list, or one list for each system
  linux: ["~/.example-agent/logs"]
  darwin: ["~/Library/Application Support/example-agent/logs"]
  win32: ["~/AppData/Roaming/example-agent/logs"]
session:                     # where each thing is in a record, as a dotted path
  id: sid                    # "$file" (the default): one session for each file
  title: title
  cwd: cwd
  parent: parent             # set for a subagent: the id of the session that started it
time: ts                     # ISO 8601, or seconds or milliseconds since 1970
role: {field: role, user: [human], assistant: [bot]}
text: content                # a string, or a list of {type, text} blocks
tool:                        # optional: the records that are tool calls
  field: type
  is: [tool_call]
  name: tool.name
  path: tool.args.path
  command: tool.args.command
  edit: [write]              # tool names that edit `path` (default: every one)
  shell: [sh]                # tool names that run `command` (default: every one)
usage:                       # optional: without it you get session counts only
  id: usage.id               # usage with a repeated id is counted once
  model: usage.model
  input: usage.input_tokens
  cached: usage.cache_read
  cache_write: usage.cache_write
  output: usage.output_tokens
  input_includes_cached: true
```

`id`, `name`, `paths`, `time`, `role` and `text` are required. A dotted path may step
into lists by number (`choices.0.text`). With `format: json`, `records` is the path to
the list of records in each file.

```sh
dt harness add-spec example-agent.yaml
dt harness test example-agent --day today
```

`add-spec` checks the spec and keeps a copy. To change it, add it again.

## A plugin

A `.py` file in `harnesses/`, named after its `id`, with a class called `Adapter` (or
an object called `adapter`) that has what `daily_tracker.harness.adapter.HarnessAdapter`
describes. It is **not read until you turn it on**:

```sh
dt settings set --scope device --key harness.adapters.my-agent.enabled --value true
```

A plugin runs as part of `dt`, with all that `dt` can do, so only turn on code you
have read. An installed package can offer one through the entry point
`daily_tracker.harness`; those are on by default.

An adapter must only read, stream what it reads and keep its memory small however
large a log is. `tests/harness_contract.py` is what one has to pass.
