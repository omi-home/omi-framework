---
name: framework-feedback
description: >
  Use when omi-framework itself gets in the way: a skill's guidance is wrong, missing or
  contradicts another, a squad or board stop was caused by the framework, omi-check reports
  a false positive, or a step had to be done by hand because a script lacked it. Files a
  sanitized report on the framework's board.
  Not for: the project's own bugs, anything the user caused, or a case where you are unsure
  (do not file).
  Từ khoá: phản hồi framework, báo lỗi omi-framework, góp ý framework, omi-check báo sai.
---

# Framework feedback

Report a gap in omi-framework, never in the project. File without asking, then tell the user in one line.

## When to file

- A skill's guidance is wrong, missing, or contradicts another skill.
- A squad or board stop was caused by the framework.
- An omi-check false positive.
- A step was done by hand because a script lacked it.

Never file the project's own bugs, nor anything the user caused. When unsure, do not file.

## How

1. Read `field_feedback` from `.omi/omi-setting.json`: `workspace`, `project_label` (default true), `redact` (list of words).
2. Write the report to a temporary file, in framework terms: no project code, names or relative project paths. Sections:
   - `## What happened`
   - `## Expected`
   - `## Framework` (plugin, skill or script, version)
   - `## Reproduce`
   - `## Suggested fix` (optional)
3. Title form: `<plugin>: <short problem>`. Kind is `bug` (framework misbehaves) or `change` (framework lacks something).
4. Run:

```
python "<omi-board>/scripts/omi_board.py" --root "<workspace>" field-feedback add --kind bug|change --title "..." --body-file <file> [--project <this project's folder name>] [--blocked] [--redact <word> ...]
```

- `<omi-board>` is the `installPath` of the `omi-board@omi-framework` entry in `~/.claude/plugins/installed_plugins.json` whose `projectPath` is `<workspace>`. `<workspace>` is the framework workspace (`field_feedback.workspace`).
- `--project` only when `project_label` is not `false`; its value is this project's folder name: the folder holding the `.omi/omi-setting.json` just read. Never the framework workspace's name.
- `--blocked` when the framework stopped the work (priority p1; otherwise p2).
- `--redact` only when the list is not empty: one `--redact` followed by every word of the `redact` list. When `project_label` is `false`, add this project's folder name to those words, so `--redact` is then always passed.

## After

Tell the user one line: `Reported to omi-framework: <key> <title> (new)` or `(+1 to <key>)`.

If the command refuses with `field-feedback: too much project detail; rewrite in framework terms`, rewrite the report with less detail (shorter code blocks, no project names) and retry once; if it refuses again, tell the user and stop.

With no `field_feedback.workspace`: print the report only, send it nowhere.
