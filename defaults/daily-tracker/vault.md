---
type: daily-tracker-vault
vault_id:
name:
schema_version: 1
created:
---
# daily-tracker

This folder is managed by daily-tracker. Settings below are shared by every device that syncs this vault.

```yaml daily-tracker
timezone: UTC
calendar:
  holidays: none               # python-holidays country code, or none
  observe_saturday_on_friday: false
  extra_holidays: []
  work_anyway: []
checkins:
  enabled: false
  days: [mon, tue, wed, thu, fri]
  start: "09:00"
  end: "17:00"
  every_minutes: 60            # or `times: ["10:00", "13:30", "15:00"]`
  plan_prompt: {enabled: true, at: start}
  wrapup_prompt: {enabled: true, at: end}
  skip_if_logged_within_minutes: 30
  suppress_after_wrapup: true
  auto_dismiss_seconds: 120
flows:
  auto_plan: true
  auto_wrapup: true
  weekly_rollup: true
  primary_device:              # device that runs scheduled flows first
  grace_minutes: 45
me:
  handles: ["@me"]
capture:
  inline_max_lines: 5
  redact_on_save: true
llm:
  model: claude-haiku-5.5
  escalation: ask              # ask | never | auto_once
  escalation_model: claude-sonnet-5.5
  escalation_daily_cap_usd: 0.25   # only used by auto_once
  flow_models: {}              # per-flow models you approved
harness:
  include_paths: []            # only agent sessions under these folders count
  exclude_paths: []
tags:
  vocabulary: []
  aliases: {}                  # another name -> the tag it stands for
  repos: {}
  patterns:
    - {regex: 'PR #(\d+)', tag: 'pr/$1'}
    - {regex: '\b[A-Z]{2,}-\d+\b', tag: 'ticket/$0'}
  keywords: {}
```
