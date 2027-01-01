# board.db schema

SQLite file `<workspace>/.omi/board/board.db` (WAL, `foreign_keys=ON`, `busy_timeout=5000`). Source of truth: `scripts/omi_board/shared/adapters/sqlite/schema.py` (`MIGRATIONS[i]` = version i + 1). Every table also has `id INTEGER PRIMARY KEY`, `created_at`, `updated_at` (UTC ISO-8601), left out of the diagram.

```mermaid
erDiagram
    projects ||--o{ milestones : has
    projects ||--o{ items : has
    milestones |o--o{ items : groups
    items |o--o{ items : "parent of"
    items ||--o{ item_labels : has
    items ||--o{ item_files : has
    items ||--o{ item_dependencies : "depends (item_id)"
    items ||--o{ item_dependencies : "is depended on (depends_on_item_id)"
    items ||--o{ item_links : has
    items ||--o{ file_locks : holds
    items ||--o| live_signs : "sign of life"
    items ||--o| merge_queue : "queued in"
    items ||--o{ agent_runs : "run for"
    items ||--o{ item_events : "history of"
    items |o--o{ findings : "found in (found_in_item_id)"
    items |o--o{ findings : "fixed by (fixed_by_item_id)"
    projects ||--o{ deleted_items : "record of"
    projects ||--o{ feedback_reports : has
    items |o--o| feedback_reports : "moved to (former_item_id)"
    feedback_reports |o--o{ feedback_reports : "same as (same_as_id)"
    feedback_reports ||--o{ feedback_fixes : "fixed by"
    items ||--o{ feedback_fixes : fixes
    projects ||--o{ documents : has
    documents ||--o{ document_versions : "versions of"
    document_versions |o--o{ documents : "approved as (approved_version_id)"
    documents |o--o{ documents : "superseded by (superseded_by_id)"
    documents ||--o{ plan_reviews : "reviews of"
    document_versions ||--o{ plan_reviews : "reviewed version"
    plan_reviews ||--o{ plan_review_findings : "has"
    accounts |o--o{ profiles : "pinned by (account_id)"
    accounts ||--o{ account_models : offers
    accounts ||--o{ account_usage_samples : "quota of"
    accounts ||--o{ account_balance_samples : "balance of"

    schema_version {
        integer version UK
    }
    projects {
        text name
    }
    milestones {
        integer project_id FK
        text name
        text due_date
        text state
    }
    items {
        integer project_id FK
        integer number
        text key UK
        text kind
        text title
        text body
        text status
        text stage
        text priority
        text assignee
        text risk
        text level
        text estimate
        text repo_path
        integer parent_item_id FK
        integer milestone_id FK
        text plan_path
        integer plan_task_number
        integer plan_sub_number
        text plan_review "running|open|clean"
        integer plan_review_findings
    }
    deleted_items {
        integer project_id FK
        integer number
        text key UK
        text kind
        text title
        text parent_key
        text reason
        text actor
        text deleted_at
        integer runs
        integer input_tokens
        integer output_tokens
        integer cache_read_tokens
        integer cache_creation_tokens
        real cost_usd
    }
    item_labels {
        integer item_id FK
        text label
    }
    item_files {
        integer item_id FK
        text path
        text action
        text origin "plan|scope"
        integer run_only "0|1"
    }
    item_dependencies {
        integer item_id FK
        integer depends_on_item_id FK
    }
    item_links {
        integer item_id FK
        text kind
        text target
    }
    file_locks {
        integer item_id FK
        text repo_path
        text path
    }
    merge_queue {
        integer item_id FK
        text state
    }
    live_signs {
        integer item_id FK
        text state "working|waiting_slot"
        text signed_at
        integer done_count
        integer total_count
    }
    agent_runs {
        integer item_id FK
        text slot
        text profile
        text harness
        text model
        text effort
        text harness_session
        integer input_tokens
        integer output_tokens
        integer cache_read_tokens
        integer cache_creation_tokens
        real cost_usd
        integer duration_ms
        text outcome
        text account
        text skills
    }
    item_events {
        integer item_id FK
        text actor
        text field
        text old_value
        text new_value
    }
    findings {
        integer number UK
        text key UK
        integer found_in_item_id FK
        text repo_path
        text file_path
        integer line_start
        integer line_end
        text severity
        text text
        text status
        text reason
        integer fixed_by_item_id FK
    }
    feedback_reports {
        integer project_id FK
        integer number
        text key UK
        text kind "bug|change|idea"
        text plugin
        text title
        text body
        integer blocked "0|1"
        text status "open|done|dismissed"
        text reason
        integer same_as_id FK
        integer former_item_id FK,UK
    }
    feedback_fixes {
        integer report_id FK
        integer item_id FK
        text origin "plan|hand"
    }
    documents {
        integer project_id FK
        text path
        text kind
        text title
        text status
        integer approved_version_id FK
        text approved_by
        text approved_at
        integer superseded_by_id FK
    }
    document_versions {
        integer document_id FK
        integer number
        text sha256
        text content
    }
    plan_reviews {
        integer document_id FK
        integer version_id FK
        integer round "1|2"
        text kind "reviewed|skipped"
        text reason
    }
    plan_review_findings {
        integer plan_review_id FK
        integer number
        text severity "bug|risk|q"
        integer line_start
        integer task_number
        integer sub_number
        text text
        text answer
    }
    squad_settings {
        text key UK
        text value
    }
    accounts {
        text name UK
        text kind
        text protocol
        text auth_header
        text base_url
        blob secret
        text secret_hint
        text fast_model
        integer priority
        integer enabled
        text resting_until
        text last_error
        text usage_retry_after
        real price_input
        real price_output
        real price_cache_read
        real price_cache_write
        text quota_source
        real min_balance
        text quota_url
    }
    account_models {
        integer account_id FK
        text model
    }
    account_usage_samples {
        integer account_id FK
        text window "five_hour|seven_day|hourly|weekly|monthly"
        real utilization
        text resets_at
        text status
        text observed_at
        text source "run|read|endpoint"
    }
    account_balance_samples {
        integer account_id FK
        real amount
        text unit
        real balance_limit
        real money
        text currency
        text plan
        integer per_minute
        integer concurrent
        text expires_at
        text observed_at
        text source "read|endpoint"
    }
    profiles {
        text name UK
        text role
        text harness
        text model
        text effort
        integer account_id FK
        text level
        integer position
        integer enabled
        text off_hours
    }
    settings_events {
        text actor
        text entity
        text name
        text field
        text old_value
        text new_value
    }
```

## Tables

- `schema_version`: one row per applied migration version.
- `projects`: the workspace's project; v1 creates row 1 named after the workspace folder.
- `milestones`: name (unique per project), due date, `open|closed`.
- `items`: work items, key `<prefix>-<n>` (numbers never reused); kind `epic|feature|nfr|change|task|bug|chore` (shown as Epic, FR, NFR, CR, Task, Bug, Chore; v2 widened it from `feature|task|bug|chore` by rebuilding the table), status `todo|in_progress|in_review|in_qc|done|blocked|cancelled` (v12 rebuilt `items` to add `cancelled`, v20 to add `in_qc`, for a parent under quality control, every row kept; v20 also gave each `epic`, `feature`, `nfr` and `change` with children that was not `done` or `cancelled` the status of its children, the innermost first, logged as actor `board`; parents in a circle kept theirs), stage `ready|running|gate|review|merging|done|fixing|waiting` or null (`waiting` = stopped where main must act; the status is kept; v4 rebuilt `items` to widen the CHECK), priority `p0..p3`, risk `low|medium|high` or null (v6 rebuilt `items` to add `medium`, every row kept), level `low|medium|high` or null (v4; set by the plan's `**Level:**`; null runs at the task's risk, or `low` when risk is null too); `(plan_path, plan_task_number, plan_sub_number)` identifies an imported plan task (0 = the plan's feature; `plan_sub_number` is v22, 0 for a task itself and 1, 2, … for its sub-tasks, so Task 5.1 and Task 5.10 are two tasks of one plan); `plan_review` `running|open|clean` or null (v20; the state of a parent's plan review, null = not known or to come) and `plan_review_findings` (its open findings); `parent_item_id` of an epic is null and an epic's children are `feature|nfr|change` (checked by the CLI).
- `deleted_items`: the record of each deleted item (v20): number (unique per project) and key, never used again, kind, title, the parent's key, reason, `actor`, `deleted_at`, and the count, tokens and cost of its runs. The keys are kept as history, not foreign keys: the items are gone.
- `item_labels`: free labels per item.
- `item_files`: the task's files from the plan (`create|modify|test`), POSIX paths relative to the repo; used for file locks and finding match. `origin` (v13) is `plan` (from the plan) or `scope` (a test or doc file the squad added to Files during a run); a plan re-import replaces the plan files and drops `scope` rows of a `done`/`cancelled` item, but keeps them while the item is open. `run_only` (v21): a `(uses ...)` test the task does not edit; it is not locked and makes no dependency.
- `item_dependencies`: item depends on another item; no self-dependency, no cycles (checked by the CLI).
- `item_links`: `spec|plan|design|branch|pr` targets.
- `file_locks`: files held by an item, unique per `(repo_path, path)`; `repo_path` is `''` when the item has no repo.
- `live_signs`: one sign of life per item the squad works on (v16): `working|waiting_slot`, `signed_at` and (v20) an optional progress count, `done_count` of `total_count`, rewritten every 30 seconds while the command holds the item and removed when it lets go; no item event is written.
- `merge_queue`: one row per queued item, `queued|merging`; order = row id (requeue re-inserts at the end).
- `agent_runs`: one row per agent run: slot, profile, harness, model, effort, the harness's session id (`harness_session`), tokens, cost, duration, outcome, and (v4) the name of the account it used (`account`, kept as history, not a foreign key: accounts may be deleted), and (v4) the skills it used (`skills`, a JSON object of skill name → count such as `{"omi-skills:execute": 1}`, null when unknown).
- `item_events`: history of every item field change (actor, field, old → new).
- `findings`: non-blocking review findings `F-<n>`: file and lines, severity `bug|risk|nit|q`, status `open|planned|fixed|dismissed`, the item they were found in and the item that fixes them.
- `feedback_reports`: reports about the framework `FB-<n>` (v19): kind `bug|change|idea`, `plugin` (`''` when unknown), title without the plugin, body, `blocked` (1 = it stopped work), stored status `open|done|dismissed` with the `reason`, `same_as_id` (the report of the same problem) and `former_item_id` (the item it was before v19: the migration copied every item labelled `field-feedback` that had no run, no child and no plan task number, and left the item as it was; or the item that `feedback adopt` moved).
- `feedback_fixes`: the items that fix a report (v19), unique per `(report_id, item_id)`; `origin` `plan` (named by a plan) or `hand` (linked by main).
- `documents`: a spec (`docs/specs/*.md`), plan (`docs/plans/*.md`) or design folder (`docs/design/<feature>`) of the workspace, path unique per project (v3); the file stays the source, the board never writes it. Kind `spec|plan|design`, title, status `draft|approved|superseded`, the approved version and who/when, the document that supersedes it; "changed since approval" = the approved version's sha256 ≠ the latest one's, computed, not stored. Item ↔ document relations are `item_links` (`spec|plan|design`, target = path).
- `document_versions`: a snapshot of a document's content, numbered 1, 2, … per document, append-only, a new one only when the sha256 differs from the latest (it may repeat an older one); a design snapshot is its files by name, each `--- <name>` then the text (`.md/.html/.css/.js/.txt` up to 512 KiB; other files only named, `(not stored)`).
- `plan_reviews`: reviews of a plan's text (v18), each tied to the `version_id` of the plan version the reviewer read (never the latest one), with `round` `1|2`, `kind` `reviewed|skipped` and `reason` (why a review was skipped).
- `plan_review_findings`: the findings of a review (v18), one row each, numbered 1, 2, … in the review (unique per `(plan_review_id, number)`): `severity` `bug|risk|q`, `line_start`, `task_number` (null when the line is in no task), `sub_number` (v22: 0 for a task itself, 1, 2, … for a sub-task such as 5.10), `text`, and `answer` once main fixed or rejected it.
- `squad_settings`: omi-squad settings, one row per key `runner|base_branch|max_parallel|max_attempts|quota_threshold|quota_stop|account_pick|gate_slots|quota_refresh_minutes|quality_control_docker` with a text value (v4; `account_pick` is `priority|least_used|round_robin`, added by migration 5, which rebuilt the key CHECK; `gate_slots` is a whole number 1..8, default 2, added by migration 7, which rebuilt the key CHECK again; `quota_refresh_minutes` is a whole number 0..1440, default 10, 0 = no periodic read, added by migration 8, which rebuilt it once more; `quality_control_docker` is `on|off`, default `off`, added by migration 15, which rebuilt it again); `quota_stop` is `on|off`, default `off`, added by migration 24, which rebuilt it again; a missing row means the default kept in code.
- `accounts`: harness accounts omi-squad runs agents with (v4): unique name, kind `subscription|api`, `protocol` `anthropic-messages|openai-chat|openai-responses|google` (null for a subscription, required for api), `auth_header` `bearer|x-api-key` (api + anthropic-messages only), `base_url` (api only; required unless anthropic-messages + x-api-key, checked by `squad_config`), the secret sealed by `secret_box` (Windows DPAPI for the board's Windows user; plain UTF-8 elsewhere) and its `secret_hint` (`...` + last 4; a hint stored earlier keeps `…` until its secret is set again), the optional `fast_model` (one of its models), failover priority among subscriptions (null for api: an api account is used only by a profile that pins it), enabled, `resting_until` and `last_error` after a usage limit (`last_error` also after a failed quota read), `usage_retry_after` (when a quota refresh may ask the usage endpoint again, from its 429 `Retry-After`), prices per million tokens (input, output, cache read, cache write), and (v14) `quota_source` (the id of the quota source its quota is read from, one of `shared/domain/quota_sources.py`'s `QUOTA_SOURCES`, fitting the account's kind; null = no quota read, never skipped for quota; migration 14 set `claude-subscription` on every subscription), `min_balance` (in the source's unit, only with a balance source; null = never skipped for balance) and `quota_url` (an `https://` URL the source reads instead of its default, only for a source whose URL is overridable).
- `account_models`: the model names an account offers to profiles (v4), unique per account; deleted with the account.
- `account_usage_samples`: observed quota windows of an account whose quota source has them (v4): window `five_hour|seven_day|hourly|weekly|monthly` (v14 rebuilt the table to add `hourly|weekly`, v17 to add `monthly`, every row kept), utilization as a fraction 0-1, `resets_at`, status, `observed_at`, `source` `run|read|endpoint` (a run's event, a `max_tokens: 0` read, the usage endpoint; added as a late v4 column, older rows `run`); written by `quota` (parsed `rate_limit_event` lines or `refresh`, by hand or by the web server's poller), pruned after 8 days on insert; deleted with the account.
- `account_balance_samples`: observed balance of an account whose quota source is a balance one (v14): `amount` left in `unit`, the optional `balance_limit`, `money` value in `currency`, `plan`, fixed rate limits `per_minute` and `concurrent`, `expires_at`, `observed_at`, `source` `read|endpoint`; deleted with the account.
- `profiles`: agent profiles (v4): unique name, role `engineer|reviewer`, harness, model, effort `low|medium|high|xhigh|max`, the optional pinned account (`account_id`; null = failover over enabled subscriptions), level `low|medium|high` (the tasks it runs) and `position` inside its role + level (1 = tried first; a new profile goes after the subscription-backed ones, or among the api-pinned ones by `price_input + price_output`, unknown last), and `enabled` (1; 0 = off: kept in place but never picked, `pick` of it is refused), and `off_hours` (v23): local hours in which `pick_for` passes the profile by, null = none. A board that applied an earlier draft of v4 gets `level` from the name (`engineer-deep`, `reviewer` → `high`, others `medium`) and positions 1..n by id on open. Migration 9 inserts the five default profiles, enabled, when `profiles` is empty and `accounts` is not (an upgraded board keeps them on); a board with no accounts keeps them off in code.
- `settings_events`: history of every squad setting, account and profile change (actor, entity `setting|account|profile`, name, field, old → new); a secret is logged only as field `secret` with value `changed`, never the secret.
