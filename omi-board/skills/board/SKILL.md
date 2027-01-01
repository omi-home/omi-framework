---
name: board
description: >
  Use when tracking the workspace's work items: import an approved plan as tasks, see what is
  open, in progress or blocked, look at one item or its history, add a bug or chore, record a
  review finding to fix later, or gather open findings into a cleanup task.
  Not for: writing the plan itself (use `plan`), carrying it out (use `execute`), or reviewing
  code (use `review`).
  Từ khoá: board, task, việc cần làm, backlog, trạng thái task, nhập plan, finding, lỗi để sau,
  dọn dẹp, milestone.
---

The board is the workspace's task store: `.omi/board/board.db`. `<omi-board>` below means
`python "<skill-dir>/../../scripts/omi_board.py" --root "<workspace>"`, where `<skill-dir>` is this
skill's base directory and `<workspace>` the folder that holds `.omi/` (never a repo root).

**Never open `board.db` directly** (no `sqlite3`, no SQL): use the CLI. Add `--json` to read the
result from stdout; errors are one `omi-board: ...` line on stderr (exit 1 bad key or value, 2 bad root or config, 3 database busy: retry).

## When to run what

- **After the user approves a plan:** `<omi-board> import-plan docs/plans/<plan>.md --repo <repo>`.
  It creates one `feature` item (titled by the plan's `# ` heading) and one `task` per `### Task <n>:` with its files; `### Task <n>.<m>:` becomes a sub-task of Task `<n>`,
  risk, dependencies (declared, plus earlier tasks that edit the same file; a (uses ...) test no step names is only run), plan/spec/design links and a
  `ui` label for tasks with a `Design:` line; new tasks of a plan the squad already started come in ready and can run at once — run `files-check` on the plan before `doc approve`. Run it again after editing the plan: it updates what
  the plan owns and never touches status, stage, assignee or milestone of an existing task. `missing` in the output
  lists tasks the board has but the plan no longer does: tell the user. Never renumber tasks in
  an imported plan (the import refuses it): items are matched by task number. Optional plan header
  lines: `**Type:** nfr` or `change` (the plan's item kind), `**Epic:** OMI-3` (its epic) and
  `**Milestone:** v0.2.0` (on the plan's item and every task; create it first with `milestone add`).
  Fix every `warning:` line import-plan prints; `files-check <plan> --repo <repo> --fix` (or `--tasks 10-11`) adds each flagged test to its task's Files (`added: Task n: <path>` lines), then run import-plan again.
- **After the user approves a spec, plan or design:** `<omi-board> doc approve docs/plans/<plan>.md --repo <repo>` (a spec or
  design: `<omi-board> doc approve <path>`, e.g. `docs/specs/<spec>.md`, or the design folder `docs/design/<feature>`). A plan refuses on a missing test: a test that uses a module a task modifies
  but is not in its Files (and not `- Unaffected:`) stops the approval with `files-check`'s lines. It also refuses without a review (`review-draft`, see the `squad` skill);
  `--no-review "<reason>"` approves without one only when the user says so. It snapshots the file and records the approval on the board; memory no longer records approvals.
  `<omi-board> doc list` shows `CHANGED yes` for a document edited since approval, the review in column `REVIEW`, `<omi-board> doc diff <path>`
  what changed; `doc sync` snapshots without approving, `doc supersede <old> --by <new>` retires one.
- **The user wants to watch the board:** tell them to run `<omi-board> web` in their own terminal
  (read-only live page in the browser; it serves until Ctrl+C).
- **What is going on:** `<omi-board> list` (filters `--status` — `ready`, `waiting`, or `todo` for both — `--stage`, `--kind`, `--assignee`, `--milestone`, `--label`, `--repo`), `<omi-board> show OMI-12` (adds
  `waiting for: OMI-1`; an `in_review` parent with a plan says `plan review to come`, `plan review running`, `plan review: 2 open findings` or `waits for quality control`; without omi-squad nothing runs quality control, so a feature of a plan stays `in_review` after its last task: close it by hand with `<omi-board> move <KEY> --status done`; a deleted key says `deleted <date> by <actor>: <reason>`), `<omi-board> history OMI-12`, `<omi-board> list --deleted`. A `todo` item prints `ready` or `waiting`, never `todo`.
- **Types:** `epic` (Epic: groups features), `feature` (FR), `nfr` (NFR: a measurable
  non-functional requirement), `change` (CR: a change to an agreed requirement), `task`, `bug`,
  `chore`. An epic has no parent and holds only FR/NFR/CR (`--parent OMI-3`); tasks, bugs and
  chores go under those. `list`/`show` print the tag: `[Bug] Login fails`; never put it in a title.
- **A bug, chore or requirement outside any plan:** `<omi-board> template bug` prints its `## `
  sections; fill them all (those marked `(optional)` may go), then `<omi-board> add bug "<title>"
  --body-file bug.md --priority p1 --repo <repo>` (or `--body "..."`). A body missing a required
  section is refused; `add` with no body stores the empty template. Priority `p0`–`p3`.
- **Split a bug or a task without a plan:** `<omi-board> add task "<title>" --parent OMI-<bug> --file modify:<path>` (repeat `--file`) splits a bug or a task without a plan; the parent is never run and is done with its last sub-task.
- **Move work by hand** (the squad moves its own items): `<omi-board> move OMI-12 --status blocked`
  or `--stage done` (`ready`/`waiting` refused: the board works them out, use `todo`); cancel with `--status cancelled --reason "<why>"` (refused with open children: add `--children` to cancel them too); `<omi-board> move OMI-12 OMI-13 --parent OMI-3`
  (`--parent none` detaches, all or nothing, a plan's task cannot move); `<omi-board> assign OMI-12 user`; `<omi-board> edit OMI-12 --priority p0`; `<omi-board> delete OMI-12 --reason "<why>" [--children] [--dry-run]` (only `cancelled` items, backs the board up first and prints the path; warns when a plan still has the task).
- **Group into a release:** `<omi-board> milestone add v0.2.0 --due 2026-12-31`, then
  `<omi-board> edit OMI-12 --milestone v0.2.0`; `<omi-board> milestone list` shows open/done counts.
- **Relations:** `<omi-board> depend OMI-14 OMI-12` (cycles are refused), `<omi-board> label OMI-12 api`, `<omi-board> link OMI-12 pr <url>`.
- **Field feedback, in the framework workspace at session start:** `<omi-board> feedback list --status new`; report them to the user and check each claim against the framework code: a fix becomes a plan task with a line `**Fixes:** FB-n`, or `<omi-board> feedback plan FB-n --item OMI-n`;
  the same problem twice is `<omi-board> feedback same FB-n FB-m`; not the framework's fault is `<omi-board> feedback dismiss FB-n --reason "<why>"`; main's own ideas: `<omi-board> field-feedback add --kind idea ...`, never a loose item.

## Squad settings

Settings, accounts and profiles live on the board, not in files: `<omi-board> squad-config show` (or the web Settings tab) lists them; secrets are never shown.

- `squad-config account refresh <name>` reads the account's quota from its quota source now (free for a balance source; a Claude subscription: one `max_tokens: 0` request). An API key's quota is read only when its account has a source: `squad-config account edit <name> --quota-source <id>` (ids in `squad-config show`), optional `--min-balance <n>` in the source's unit.
- When a subscription runs out, turn it off by hand: `squad-config account edit <name> --disable`, and `--enable` when it is back. To keep quota of a Claude subscription for the main session: `squad-config set quota_threshold 70` and `squad-config set quota_stop on` (default `off`). At the threshold the subscription gets no new run until its window resets; a running agent goes on. The use is known from runs and from the page's reads, so keep `web` running.
- When a model costs more at some hours, `<omi-board> squad-config profile add|edit <name> --off-hours "mon-fri 08:00-11:00,13:00-17:00"` (local time, `none` clears): inside them `pick --role --level` passes the profile by, `pick <name>` does not.
- `quality_control_docker` (`on|off`, default `off`; `squad-config set quality_control_docker on`) gives the quality control agent the host's Docker: it reaches everything Docker can reach, including other containers, volumes and host files.
- A secret only by stdin: `--secret -` on `account add|edit`, never on the command line.
- `squad-config account models <name> --fetch` prints the provider's model names (saves nothing).
- `import-setting`: run it only once omi-squad reads its config from the board.

## Findings to fix later

A finding is a review comment the user or main decided **not** to fix before merging. A finding that must be fixed now goes back to the task instead.

1. Copy the deferred `quick` review lines, unchanged, into a file, e.g.
   `api/orders/handler.go:L42: nit: name too short. Rename to orderCount.`
2. `<omi-board> finding add --item OMI-12 --from deferred.md` (add `--file <path>` for lines
   without a file). One at a time: `--file F --line 42 --severity nit --text "..."`.
3. `<omi-board> finding list --status open --repo <repo>` shows what is waiting. When a repo has
   piled up enough, ask the user, then `<omi-board> add chore "Clean up open findings in <repo>"`
   and put the finding keys in its body.

The squad picks findings for a new task by itself (`finding match`, at most 3, only on the task's
own files, only `nit`). A `risk` finding is fixed through a plan task, or gathered into a cleanup
task by main. A finding with an `outside Files: <path>` marker keeps it and is never attached by
itself: fix it through a plan task that lists that path. By hand: `<omi-board> finding dismiss F-7 --reason "<why>"`. To reopen a planned finding that needs a file outside a task's Files: `<omi-board> finding release F-7 --outside <path>`.

## Backups

`import-plan` backs the board up first when it already has items; `<omi-board> backup` does it on
demand. Backups are `.omi/board/backups/board-<UTC time>.db`, newest 10 kept.
