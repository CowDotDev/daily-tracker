# Changelog

## Unreleased

- Core foundation: `dt init` (create or adopt a vault), `dt vault show`,
  `dt settings schema|get|set|unset`, `dt registry`, `dt migrate` and a first
  `dt doctor`, all with `--json`.
- Vault writes are locked, atomic and keep line endings; a vault in a newer format is
  read-only.
- Capture: `dt "text"`, `log`, `todo` (with `--due`, `list`, `done`), `thought`, `meeting`,
  `note`, `snip` and `add`, plus the `t:` `th:` `m:` `s:` `n:` prefixes. Every capture is
  logged in the vault's capture ledger, and things that look like secrets are redacted.
- `dt edit`, `dt read` and `dt write` (saves only if the file has not changed).
- Note types can declare `prefix`, `body: code` and `clipboard`. A vault set up before
  this keeps its registry, so add those keys to get the `m:` `s:` `n:` prefixes.
