"""Board schema as ordered migrations: MIGRATIONS[i] is schema version i + 1. Never edit a released one; append."""
import sqlite3

_NOW = "(strftime('%Y-%m-%dT%H:%M:%fZ','now'))"
_STAMPS = f"created_at TEXT NOT NULL DEFAULT {_NOW},\n    updated_at TEXT NOT NULL DEFAULT {_NOW}"

# items rebuilt with `waiting` in the stage CHECK (SQLite cannot widen a CHECK) and the level column last, as
# ALTER TABLE ADD COLUMN placed it. Used by migration 4, with risk widened by migration 6, with status widened by
# migration 12, with status widened and the plan review added by migration 20, with the sub-number added by
# migration 22, and by _widen_stage for a dev board that applied a draft of migration 4.
_ITEMS_REBUILD = f"""
CREATE TABLE items_new (
    id INTEGER PRIMARY KEY,
    project_id INTEGER NOT NULL REFERENCES projects(id),
    number INTEGER NOT NULL,
    key TEXT NOT NULL UNIQUE,
    kind TEXT NOT NULL CHECK (kind IN ('epic','feature','nfr','change','task','bug','chore')),
    title TEXT NOT NULL,
    body TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'todo' CHECK (status IN ('todo','in_progress','in_review','done','blocked')),
    stage TEXT CHECK (stage IN ('ready','running','gate','review','merging','done','fixing','waiting')),
    priority TEXT NOT NULL DEFAULT 'p2' CHECK (priority IN ('p0','p1','p2','p3')),
    assignee TEXT,
    risk TEXT CHECK (risk IN ('low','high')),
    estimate TEXT,
    repo_path TEXT,
    parent_item_id INTEGER REFERENCES items(id),
    milestone_id INTEGER REFERENCES milestones(id),
    plan_path TEXT,
    plan_task_number INTEGER,
    {_STAMPS},
    level TEXT CHECK (level IN ('low','medium','high')),
    UNIQUE (project_id, number),
    UNIQUE (plan_path, plan_task_number)
);
INSERT INTO items_new SELECT *{{fill}} FROM items;
DROP TABLE items;
ALTER TABLE items_new RENAME TO items;
CREATE INDEX items_parent_item_id ON items(parent_item_id);
CREATE INDEX items_milestone_id ON items(milestone_id);
"""

MIGRATIONS: list[str] = [
    f"""
CREATE TABLE schema_version (
    id INTEGER PRIMARY KEY,
    version INTEGER NOT NULL UNIQUE,
    {_STAMPS}
);
CREATE TABLE projects (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    {_STAMPS}
);
CREATE TABLE milestones (
    id INTEGER PRIMARY KEY,
    project_id INTEGER NOT NULL REFERENCES projects(id),
    name TEXT NOT NULL,
    due_date TEXT,
    state TEXT NOT NULL DEFAULT 'open' CHECK (state IN ('open','closed')),
    {_STAMPS},
    UNIQUE (project_id, name)
);
CREATE TABLE items (
    id INTEGER PRIMARY KEY,
    project_id INTEGER NOT NULL REFERENCES projects(id),
    number INTEGER NOT NULL,
    key TEXT NOT NULL UNIQUE,
    kind TEXT NOT NULL CHECK (kind IN ('feature','task','bug','chore')),
    title TEXT NOT NULL,
    body TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'todo' CHECK (status IN ('todo','in_progress','in_review','done','blocked')),
    stage TEXT CHECK (stage IN ('ready','running','gate','review','merging','done','fixing')),
    priority TEXT NOT NULL DEFAULT 'p2' CHECK (priority IN ('p0','p1','p2','p3')),
    assignee TEXT,
    risk TEXT CHECK (risk IN ('low','high')),
    estimate TEXT,
    repo_path TEXT,
    parent_item_id INTEGER REFERENCES items(id),
    milestone_id INTEGER REFERENCES milestones(id),
    plan_path TEXT,
    plan_task_number INTEGER,
    {_STAMPS},
    UNIQUE (project_id, number),
    UNIQUE (plan_path, plan_task_number)
);
CREATE INDEX items_parent_item_id ON items(parent_item_id);
CREATE INDEX items_milestone_id ON items(milestone_id);
CREATE TABLE item_labels (
    id INTEGER PRIMARY KEY,
    item_id INTEGER NOT NULL REFERENCES items(id),
    label TEXT NOT NULL,
    {_STAMPS},
    UNIQUE (item_id, label)
);
CREATE TABLE item_files (
    id INTEGER PRIMARY KEY,
    item_id INTEGER NOT NULL REFERENCES items(id),
    path TEXT NOT NULL,
    action TEXT NOT NULL CHECK (action IN ('create','modify','test')),
    {_STAMPS},
    UNIQUE (item_id, path)
);
CREATE TABLE item_dependencies (
    id INTEGER PRIMARY KEY,
    item_id INTEGER NOT NULL REFERENCES items(id),
    depends_on_item_id INTEGER NOT NULL REFERENCES items(id),
    {_STAMPS},
    UNIQUE (item_id, depends_on_item_id),
    CHECK (item_id <> depends_on_item_id)
);
CREATE INDEX item_dependencies_depends_on_item_id ON item_dependencies(depends_on_item_id);
CREATE TABLE item_links (
    id INTEGER PRIMARY KEY,
    item_id INTEGER NOT NULL REFERENCES items(id),
    kind TEXT NOT NULL CHECK (kind IN ('spec','plan','design','branch','pr')),
    target TEXT NOT NULL,
    {_STAMPS},
    UNIQUE (item_id, kind, target)
);
CREATE TABLE file_locks (
    id INTEGER PRIMARY KEY,
    item_id INTEGER NOT NULL REFERENCES items(id),
    repo_path TEXT NOT NULL DEFAULT '',
    path TEXT NOT NULL,
    {_STAMPS},
    UNIQUE (repo_path, path)
);
CREATE INDEX file_locks_item_id ON file_locks(item_id);
CREATE TABLE merge_queue (
    id INTEGER PRIMARY KEY,
    item_id INTEGER NOT NULL UNIQUE REFERENCES items(id),
    state TEXT NOT NULL DEFAULT 'queued' CHECK (state IN ('queued','merging')),
    {_STAMPS}
);
CREATE TABLE agent_runs (
    id INTEGER PRIMARY KEY,
    item_id INTEGER NOT NULL REFERENCES items(id),
    slot TEXT,
    profile TEXT,
    harness TEXT,
    model TEXT,
    effort TEXT,
    harness_session TEXT,
    input_tokens INTEGER,
    output_tokens INTEGER,
    cache_read_tokens INTEGER,
    cache_creation_tokens INTEGER,
    cost_usd REAL,
    duration_ms INTEGER,
    outcome TEXT,
    {_STAMPS}
);
CREATE INDEX agent_runs_item_id ON agent_runs(item_id);
CREATE TABLE item_events (
    id INTEGER PRIMARY KEY,
    item_id INTEGER NOT NULL REFERENCES items(id),
    actor TEXT NOT NULL,
    field TEXT NOT NULL,
    old_value TEXT,
    new_value TEXT,
    {_STAMPS}
);
CREATE INDEX item_events_item_id ON item_events(item_id);
CREATE TABLE findings (
    id INTEGER PRIMARY KEY,
    number INTEGER NOT NULL UNIQUE,
    key TEXT NOT NULL UNIQUE,
    found_in_item_id INTEGER REFERENCES items(id),
    repo_path TEXT,
    file_path TEXT NOT NULL,
    line_start INTEGER NOT NULL,
    line_end INTEGER,
    severity TEXT NOT NULL CHECK (severity IN ('bug','risk','nit','q')),
    text TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open','planned','fixed','dismissed')),
    reason TEXT,
    fixed_by_item_id INTEGER REFERENCES items(id),
    {_STAMPS}
);
CREATE INDEX findings_found_in_item_id ON findings(found_in_item_id);
CREATE INDEX findings_fixed_by_item_id ON findings(fixed_by_item_id);
""",
    # 2: kinds epic, nfr (non-functional requirement) and change (change request). SQLite cannot widen a CHECK, so
    # items is rebuilt with the same columns, ids, constraints and indexes (migrate() runs it with foreign keys off).
    f"""
CREATE TABLE items_new (
    id INTEGER PRIMARY KEY,
    project_id INTEGER NOT NULL REFERENCES projects(id),
    number INTEGER NOT NULL,
    key TEXT NOT NULL UNIQUE,
    kind TEXT NOT NULL CHECK (kind IN ('epic','feature','nfr','change','task','bug','chore')),
    title TEXT NOT NULL,
    body TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'todo' CHECK (status IN ('todo','in_progress','in_review','done','blocked')),
    stage TEXT CHECK (stage IN ('ready','running','gate','review','merging','done','fixing')),
    priority TEXT NOT NULL DEFAULT 'p2' CHECK (priority IN ('p0','p1','p2','p3')),
    assignee TEXT,
    risk TEXT CHECK (risk IN ('low','high')),
    estimate TEXT,
    repo_path TEXT,
    parent_item_id INTEGER REFERENCES items(id),
    milestone_id INTEGER REFERENCES milestones(id),
    plan_path TEXT,
    plan_task_number INTEGER,
    {_STAMPS},
    UNIQUE (project_id, number),
    UNIQUE (plan_path, plan_task_number)
);
INSERT INTO items_new SELECT * FROM items;
DROP TABLE items;
ALTER TABLE items_new RENAME TO items;
CREATE INDEX items_parent_item_id ON items(parent_item_id);
CREATE INDEX items_milestone_id ON items(milestone_id);
""",
    # 3: spec/plan/design documents snapshotted from docs/ (the files stay the source) with one version per sha256.
    f"""
CREATE TABLE documents (
    id INTEGER PRIMARY KEY,
    project_id INTEGER NOT NULL REFERENCES projects(id),
    path TEXT NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('spec','plan','design')),
    title TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'draft' CHECK (status IN ('draft','approved','superseded')),
    approved_version_id INTEGER REFERENCES document_versions(id),
    approved_by TEXT,
    approved_at TEXT,
    superseded_by_id INTEGER REFERENCES documents(id),
    {_STAMPS},
    UNIQUE (project_id, path)
);
CREATE INDEX documents_approved_version_id ON documents(approved_version_id);
CREATE INDEX documents_superseded_by_id ON documents(superseded_by_id);
CREATE TABLE document_versions (
    id INTEGER PRIMARY KEY,
    document_id INTEGER NOT NULL REFERENCES documents(id),
    number INTEGER NOT NULL,
    sha256 TEXT NOT NULL,
    content TEXT NOT NULL,
    {_STAMPS},
    UNIQUE (document_id, number)
);
""",
    # 4: squad configuration on the board: settings (defaults live in code), accounts with a sealed secret
    # (secret_box), their protocol and model list, quota samples per subscription (and when the usage endpoint may
    # be asked again), profiles with an optional pinned account, their change history, and the account each run
    # used (a name kept as history, not a foreign key: accounts may be deleted). Cross-field rules (base URL, priority,
    # pins, profile positions) live in the profiles feature. Each profile has a level and a position inside its role + level
    # (1 = tried first). Also each item's level (set by the plan; NULL falls back by risk) and the skills
    # each run used (JSON object: skill name -> count). items is rebuilt to add level and the stage `waiting`.
    f"""
CREATE TABLE squad_settings (
    id INTEGER PRIMARY KEY,
    key TEXT NOT NULL UNIQUE CHECK (key IN ('runner','base_branch','max_parallel','max_attempts','quota_threshold')),
    value TEXT NOT NULL,
    {_STAMPS}
);
CREATE TABLE accounts (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL UNIQUE,
    kind TEXT NOT NULL CHECK (kind IN ('subscription','api')),
    protocol TEXT CHECK (protocol IN ('anthropic-messages','openai-chat','openai-responses','google')),
    auth_header TEXT CHECK (auth_header IN ('bearer','x-api-key')),
    base_url TEXT,
    secret BLOB,
    secret_hint TEXT,
    fast_model TEXT,
    priority INTEGER,
    enabled INTEGER NOT NULL DEFAULT 1,
    resting_until TEXT,
    last_error TEXT,
    usage_retry_after TEXT,
    price_input REAL,
    price_output REAL,
    price_cache_read REAL,
    price_cache_write REAL,
    {_STAMPS},
    CHECK ((kind = 'api') = (protocol IS NOT NULL)),
    CHECK (auth_header IS NULL OR protocol = 'anthropic-messages')
);
CREATE TABLE account_models (
    id INTEGER PRIMARY KEY,
    account_id INTEGER NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
    model TEXT NOT NULL,
    {_STAMPS},
    UNIQUE (account_id, model)
);
CREATE TABLE account_usage_samples (
    id INTEGER PRIMARY KEY,
    account_id INTEGER NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
    window TEXT NOT NULL CHECK (window IN ('five_hour','seven_day')),
    utilization REAL NOT NULL,
    resets_at TEXT,
    status TEXT NOT NULL,
    observed_at TEXT NOT NULL,
    source TEXT NOT NULL DEFAULT 'run' CHECK (source IN ('run','read','endpoint')),
    {_STAMPS}
);
CREATE INDEX account_usage_samples_account_window ON account_usage_samples(account_id, window, observed_at);
CREATE TABLE profiles (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL UNIQUE,
    role TEXT NOT NULL CHECK (role IN ('engineer','reviewer')),
    harness TEXT NOT NULL,
    model TEXT NOT NULL,
    effort TEXT NOT NULL CHECK (effort IN ('low','medium','high','xhigh','max')),
    account_id INTEGER REFERENCES accounts(id),
    level TEXT NOT NULL CHECK (level IN ('low','medium','high')),
    position INTEGER NOT NULL,
    enabled INTEGER NOT NULL DEFAULT 1 CHECK (enabled IN (0,1)),
    {_STAMPS}
);
CREATE INDEX profiles_account_id ON profiles(account_id);
CREATE TABLE settings_events (
    id INTEGER PRIMARY KEY,
    actor TEXT NOT NULL,
    entity TEXT NOT NULL CHECK (entity IN ('setting','account','profile')),
    name TEXT NOT NULL,
    field TEXT NOT NULL,
    old_value TEXT,
    new_value TEXT,
    {_STAMPS}
);
ALTER TABLE agent_runs ADD COLUMN account TEXT;
ALTER TABLE agent_runs ADD COLUMN skills TEXT;
""" + _ITEMS_REBUILD.format(fill=", NULL"),
    # 5: squad_settings accepts account_pick (rebuilt: SQLite cannot alter a CHECK); every row is kept.
    f"""
CREATE TABLE squad_settings_new (
    id INTEGER PRIMARY KEY,
    key TEXT NOT NULL UNIQUE CHECK (key IN ('runner','base_branch','max_parallel','max_attempts','quota_threshold','account_pick')),
    value TEXT NOT NULL,
    {_STAMPS}
);
INSERT INTO squad_settings_new(id, key, value, created_at, updated_at) SELECT id, key, value, created_at, updated_at FROM squad_settings;
DROP TABLE squad_settings;
ALTER TABLE squad_settings_new RENAME TO squad_settings;
""",
    # 6: risk accepts medium (items rebuilt: SQLite cannot widen a CHECK); every row keeps its id and risk.
    _ITEMS_REBUILD.replace("risk IN ('low','high')", "risk IN ('low','medium','high')").format(fill=""),
    # 7: squad_settings accepts gate_slots (rebuilt: SQLite cannot alter a CHECK); every row is kept.
    f"""
CREATE TABLE squad_settings_new (
    id INTEGER PRIMARY KEY,
    key TEXT NOT NULL UNIQUE CHECK (key IN ('runner','base_branch','max_parallel','max_attempts','quota_threshold','account_pick','gate_slots')),
    value TEXT NOT NULL,
    {_STAMPS}
);
INSERT INTO squad_settings_new(id, key, value, created_at, updated_at) SELECT id, key, value, created_at, updated_at FROM squad_settings;
DROP TABLE squad_settings;
ALTER TABLE squad_settings_new RENAME TO squad_settings;
""",
    # 8: squad_settings accepts quota_refresh_minutes (rebuilt: SQLite cannot alter a CHECK); every row is kept.
    f"""
CREATE TABLE squad_settings_new (
    id INTEGER PRIMARY KEY,
    key TEXT NOT NULL UNIQUE CHECK (key IN ('runner','base_branch','max_parallel','max_attempts','quota_threshold','account_pick','gate_slots','quota_refresh_minutes')),
    value TEXT NOT NULL,
    {_STAMPS}
);
INSERT INTO squad_settings_new(id, key, value, created_at, updated_at) SELECT id, key, value, created_at, updated_at FROM squad_settings;
DROP TABLE squad_settings;
ALTER TABLE squad_settings_new RENAME TO squad_settings;
""",
    # 9: a board that has accounts but no profile rows read the defaults, which are now off: store them on (snapshot of
    # profiles.domain.defaults.DEFAULT_PROFILES). A board without accounts keeps the defaults off in code.
    """
INSERT INTO profiles(name, role, harness, model, effort, level, position, enabled)
SELECT name, role, harness, model, effort, level, position, 1 FROM (
    SELECT 'engineer' AS name, 'engineer' AS role, 'claudecode' AS harness, 'sonnet' AS model, 'medium' AS effort, 'medium' AS level, 1 AS position, 1 AS ord
    UNION ALL SELECT 'engineer-deep', 'engineer', 'claudecode', 'opus', 'high', 'high', 1, 2
    UNION ALL SELECT 'reviewer', 'reviewer', 'claudecode', 'opus', 'high', 'high', 1, 3
    UNION ALL SELECT 'reviewer-medium', 'reviewer', 'claudecode', 'sonnet', 'medium', 'medium', 1, 4
    UNION ALL SELECT 'engineer-low', 'engineer', 'claudecode', 'sonnet', 'low', 'low', 1, 5
) WHERE NOT EXISTS (SELECT 1 FROM profiles) AND EXISTS (SELECT 1 FROM accounts) ORDER BY ord;
""",
    # 10: quality control profiles; SQLite cannot widen a CHECK, so rebuild and retain every profile.
    f"""
CREATE TABLE profiles_new (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL UNIQUE,
    role TEXT NOT NULL CHECK (role IN ('engineer','reviewer','quality-control-engineer')),
    harness TEXT NOT NULL,
    model TEXT NOT NULL,
    effort TEXT NOT NULL CHECK (effort IN ('low','medium','high','xhigh','max')),
    account_id INTEGER REFERENCES accounts(id),
    level TEXT NOT NULL CHECK (level IN ('low','medium','high')),
    position INTEGER NOT NULL,
    enabled INTEGER NOT NULL DEFAULT 1 CHECK (enabled IN (0,1)),
    {_STAMPS}
);
INSERT INTO profiles_new SELECT id, name, role, harness, model, effort, account_id,
       level, position, enabled, created_at, updated_at FROM profiles;
DROP TABLE profiles;
ALTER TABLE profiles_new RENAME TO profiles;
CREATE INDEX profiles_account_id ON profiles(account_id);
    """,
    # 11: seed the quality-control-engineer profile on boards with existing profiles.
    """
INSERT OR IGNORE INTO profiles(name, role, harness, model, effort, level, position, enabled)
SELECT 'quality-control-engineer', 'quality-control-engineer', 'claudecode', 'opus', 'high', 'high', 1, 0
WHERE EXISTS (SELECT 1 FROM profiles)
  AND NOT EXISTS (SELECT 1 FROM profiles WHERE role='quality-control-engineer');
""",
    # 12: status accepts cancelled (items rebuilt: SQLite cannot widen a CHECK); every row, key and index is kept.
    _ITEMS_REBUILD.replace("risk IN ('low','high')", "risk IN ('low','medium','high')").replace(
        "status IN ('todo','in_progress','in_review','done','blocked')",
        "status IN ('todo','in_progress','in_review','done','blocked','cancelled')").format(fill=""),
    # 13: item_files.origin: 'plan' (default, from the plan) or 'scope' (added by the squad during a run for a
    # test or doc file outside Files). SQLite cannot add a CHECK by ALTER, so item_files is rebuilt; every row,
    # id and index is kept.
    f"""
CREATE TABLE item_files_new (
    id INTEGER PRIMARY KEY,
    item_id INTEGER NOT NULL REFERENCES items(id),
    path TEXT NOT NULL,
    action TEXT NOT NULL CHECK (action IN ('create','modify','test')),
    origin TEXT NOT NULL DEFAULT 'plan' CHECK (origin IN ('plan','scope')),
    {_STAMPS},
    UNIQUE (item_id, path)
);
INSERT INTO item_files_new(id, item_id, path, action, origin, created_at, updated_at)
SELECT id, item_id, path, action, 'plan', created_at, updated_at FROM item_files;
DROP TABLE item_files;
ALTER TABLE item_files_new RENAME TO item_files;
""",
    # 14: a quota source per account (every subscription reads Claude's windows; api accounts none), its minimum
    # balance and URL override; window samples widened to hourly/weekly (rebuilt: SQLite cannot widen a CHECK;
    # every row, id and index is kept); balance samples in their own table.
    f"""
ALTER TABLE accounts ADD COLUMN quota_source TEXT;
ALTER TABLE accounts ADD COLUMN min_balance REAL;
ALTER TABLE accounts ADD COLUMN quota_url TEXT;
UPDATE accounts SET quota_source='claude-subscription' WHERE kind='subscription';
CREATE TABLE account_usage_samples_new (
    id INTEGER PRIMARY KEY,
    account_id INTEGER NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
    window TEXT NOT NULL CHECK (window IN ('five_hour','seven_day','hourly','weekly')),
    utilization REAL NOT NULL,
    resets_at TEXT,
    status TEXT NOT NULL,
    observed_at TEXT NOT NULL,
    source TEXT NOT NULL DEFAULT 'run' CHECK (source IN ('run','read','endpoint')),
    {_STAMPS}
);
INSERT INTO account_usage_samples_new(id, account_id, window, utilization, resets_at, status, observed_at, source,
                                      created_at, updated_at)
SELECT id, account_id, window, utilization, resets_at, status, observed_at, source, created_at, updated_at
FROM account_usage_samples;
DROP TABLE account_usage_samples;
ALTER TABLE account_usage_samples_new RENAME TO account_usage_samples;
CREATE INDEX account_usage_samples_account_window ON account_usage_samples(account_id, window, observed_at);
CREATE TABLE account_balance_samples (
    id INTEGER PRIMARY KEY,
    account_id INTEGER NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
    amount REAL NOT NULL,
    unit TEXT NOT NULL,
    balance_limit REAL,
    money REAL,
    currency TEXT,
    plan TEXT,
    per_minute INTEGER,
    concurrent INTEGER,
    expires_at TEXT,
    observed_at TEXT NOT NULL,
    source TEXT NOT NULL CHECK (source IN ('read','endpoint')),
    {_STAMPS}
);
CREATE INDEX account_balance_samples_account_observed ON account_balance_samples(account_id, observed_at);
""",
    # 15: squad_settings accepts quality_control_docker (rebuilt: SQLite cannot alter a CHECK); every row is kept.
    f"""
CREATE TABLE squad_settings_new (
    id INTEGER PRIMARY KEY,
    key TEXT NOT NULL UNIQUE CHECK (key IN ('runner','base_branch','max_parallel','max_attempts','quota_threshold','account_pick','gate_slots','quota_refresh_minutes','quality_control_docker')),
    value TEXT NOT NULL,
    {_STAMPS}
);
INSERT INTO squad_settings_new(id, key, value, created_at, updated_at) SELECT id, key, value, created_at, updated_at FROM squad_settings;
DROP TABLE squad_settings;
ALTER TABLE squad_settings_new RENAME TO squad_settings;
""",
    # 16: one sign of life per item the squad works on: state + time (the page judges its age); a killed
    # command leaves its sign behind, a clean exit removes it.
    f"""
CREATE TABLE live_signs (
    id INTEGER PRIMARY KEY,
    item_id INTEGER NOT NULL UNIQUE REFERENCES items(id),
    state TEXT NOT NULL CHECK (state IN ('working','waiting_slot')),
    signed_at TEXT NOT NULL,
    {_STAMPS}
);
""",
    # 17: window samples accept monthly (rebuilt: SQLite cannot widen a CHECK); every row, id and index is kept.
    f"""
CREATE TABLE account_usage_samples_new (
    id INTEGER PRIMARY KEY,
    account_id INTEGER NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
    window TEXT NOT NULL CHECK (window IN ('five_hour','seven_day','hourly','weekly','monthly')),
    utilization REAL NOT NULL,
    resets_at TEXT,
    status TEXT NOT NULL,
    observed_at TEXT NOT NULL,
    source TEXT NOT NULL DEFAULT 'run' CHECK (source IN ('run','read','endpoint')),
    {_STAMPS}
);
INSERT INTO account_usage_samples_new(id, account_id, window, utilization, resets_at, status, observed_at, source,
                                      created_at, updated_at)
SELECT id, account_id, window, utilization, resets_at, status, observed_at, source, created_at, updated_at
FROM account_usage_samples;
DROP TABLE account_usage_samples;
ALTER TABLE account_usage_samples_new RENAME TO account_usage_samples;
CREATE INDEX account_usage_samples_account_window ON account_usage_samples(account_id, window, observed_at);
""",
    # 18: the reviews of a plan's text, tied to the version the reviewer read; findings carry their answers.
    f"""
CREATE TABLE plan_reviews (
    id INTEGER PRIMARY KEY,
    document_id INTEGER NOT NULL REFERENCES documents(id),
    version_id INTEGER NOT NULL REFERENCES document_versions(id),
    round INTEGER NOT NULL CHECK (round IN (1, 2)),
    kind TEXT NOT NULL CHECK (kind IN ('reviewed','skipped')),
    reason TEXT,
    {_STAMPS}
);
CREATE INDEX plan_reviews_document_id ON plan_reviews(document_id);
CREATE TABLE plan_review_findings (
    id INTEGER PRIMARY KEY,
    plan_review_id INTEGER NOT NULL REFERENCES plan_reviews(id),
    number INTEGER NOT NULL,
    severity TEXT NOT NULL CHECK (severity IN ('bug','risk','q')),
    line_start INTEGER NOT NULL,
    task_number INTEGER,
    text TEXT NOT NULL,
    answer TEXT,
    {_STAMPS},
    UNIQUE (plan_review_id, number)
);
""",
    # 19: reports about the framework and the items that fix them. The items labelled field-feedback become reports,
    # numbered in the order of their number; one the squad ran, one with children and a plan's own stay items only.
    f"""
CREATE TABLE feedback_reports (
    id INTEGER PRIMARY KEY,
    project_id INTEGER NOT NULL REFERENCES projects(id),
    number INTEGER NOT NULL,
    key TEXT NOT NULL UNIQUE,
    kind TEXT NOT NULL CHECK (kind IN ('bug','change','idea')),
    plugin TEXT NOT NULL DEFAULT '',
    title TEXT NOT NULL,
    body TEXT NOT NULL,
    blocked INTEGER NOT NULL DEFAULT 0 CHECK (blocked IN (0,1)),
    status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open','done','dismissed')),
    reason TEXT,
    same_as_id INTEGER REFERENCES feedback_reports(id),
    former_item_id INTEGER UNIQUE REFERENCES items(id),
    {_STAMPS},
    UNIQUE (project_id, number)
);
CREATE INDEX feedback_reports_same_as_id ON feedback_reports(same_as_id);
CREATE TABLE feedback_fixes (
    id INTEGER PRIMARY KEY,
    report_id INTEGER NOT NULL REFERENCES feedback_reports(id),
    item_id INTEGER NOT NULL REFERENCES items(id),
    origin TEXT NOT NULL CHECK (origin IN ('plan','hand')),
    {_STAMPS},
    UNIQUE (report_id, item_id)
);
CREATE INDEX feedback_fixes_item_id ON feedback_fixes(item_id);
INSERT INTO feedback_reports(project_id, number, key, kind, plugin, title, body, blocked, status, reason,
                             former_item_id, created_at, updated_at)
SELECT project_id, position, 'FB-' || position,
       CASE WHEN kind IN ('bug','change') THEN kind ELSE 'idea' END,
       CASE WHEN colon > 0 THEN trim(substr(title, 1, colon - 1)) ELSE '' END,
       CASE WHEN colon > 0 THEN trim(substr(title, colon + 1)) ELSE title END,
       body, priority IN ('p0','p1'),
       CASE status WHEN 'done' THEN 'done' WHEN 'cancelled' THEN 'dismissed' ELSE 'open' END,
       CASE status WHEN 'cancelled' THEN 'closed before the Feedback section' END,
       id, created_at, updated_at
FROM (
    SELECT i.*, instr(i.title, ':') AS colon, row_number() OVER (ORDER BY i.number, i.id) AS position
    FROM items i
    WHERE i.plan_task_number IS NULL
      AND EXISTS (SELECT 1 FROM item_labels l WHERE l.item_id = i.id AND l.label = 'field-feedback')
      AND NOT EXISTS (SELECT 1 FROM agent_runs r WHERE r.item_id = i.id)
      AND NOT EXISTS (SELECT 1 FROM items c WHERE c.parent_item_id = i.id)
) ORDER BY position;
""",
    # 20: status accepts in_qc, and a parent keeps the state of its plan review (items rebuilt: SQLite cannot widen a
    # CHECK); a sign of life may carry a count; a record of each deleted item. Every row, id and index is kept, then
    # the open parents get the status of their children, logged as `board`: a copy of the rule at this version, as a
    # migration does not import a use case. A child that became a feedback report does not count. The trigger sets
    # one parent per row of parent_status, and the rows come in order of the number of items below the parent: a
    # parent has more below it than any parent under it, so it reads their new status. Parents in a circle keep theirs.
    _ITEMS_REBUILD.replace("risk IN ('low','high')", "risk IN ('low','medium','high')").replace(
        "status IN ('todo','in_progress','in_review','done','blocked')",
        "status IN ('todo','in_progress','in_review','in_qc','done','blocked','cancelled')").replace(
        "    level TEXT CHECK (level IN ('low','medium','high')),\n",
        "    level TEXT CHECK (level IN ('low','medium','high')),\n"
        "    plan_review TEXT CHECK (plan_review IN ('running','open','clean')),\n"
        "    plan_review_findings INTEGER,\n").format(fill=", NULL, NULL") + f"""
CREATE TABLE live_signs_new (
    id INTEGER PRIMARY KEY,
    item_id INTEGER NOT NULL UNIQUE REFERENCES items(id),
    state TEXT NOT NULL CHECK (state IN ('working','waiting_slot')),
    signed_at TEXT NOT NULL,
    done_count INTEGER,
    total_count INTEGER,
    {_STAMPS}
);
INSERT INTO live_signs_new(id, item_id, state, signed_at, created_at, updated_at)
SELECT id, item_id, state, signed_at, created_at, updated_at FROM live_signs;
DROP TABLE live_signs;
ALTER TABLE live_signs_new RENAME TO live_signs;
CREATE TABLE deleted_items (
    id INTEGER PRIMARY KEY,
    project_id INTEGER NOT NULL REFERENCES projects(id),
    number INTEGER NOT NULL,
    key TEXT NOT NULL UNIQUE,
    kind TEXT NOT NULL,
    title TEXT NOT NULL,
    parent_key TEXT,
    reason TEXT NOT NULL,
    actor TEXT NOT NULL,
    deleted_at TEXT NOT NULL,
    runs INTEGER,
    input_tokens INTEGER,
    output_tokens INTEGER,
    cache_read_tokens INTEGER,
    cache_creation_tokens INTEGER,
    cost_usd REAL,
    {_STAMPS},
    UNIQUE (project_id, number)
);
CREATE TEMP TABLE parent_status (item_id INTEGER PRIMARY KEY, old_status TEXT, reviewed INTEGER, new_status TEXT);
CREATE TEMP TRIGGER parent_follows_children AFTER INSERT ON parent_status BEGIN
    UPDATE parent_status SET new_status = (
        SELECT CASE WHEN sum(c.status NOT IN ('done','cancelled')) = 0 THEN
                         CASE WHEN NEW.reviewed AND sum(c.status = 'done') > 0 THEN 'in_review' ELSE 'done' END
                    WHEN sum(c.status NOT IN ('todo','cancelled')) > 0 THEN 'in_progress'
                    ELSE 'todo' END
        FROM items c
        WHERE c.parent_item_id = NEW.item_id
          AND NOT EXISTS (SELECT 1 FROM feedback_reports r WHERE r.former_item_id = c.id)
        GROUP BY c.parent_item_id
    ) WHERE item_id = NEW.item_id;
    INSERT INTO item_events(item_id, actor, field, old_value, new_value)
    SELECT item_id, 'board', 'status', old_status, new_status FROM parent_status
    WHERE item_id = NEW.item_id AND new_status <> old_status;
    UPDATE items SET status = (SELECT new_status FROM parent_status WHERE item_id = NEW.item_id), updated_at = {_NOW}
    WHERE id = NEW.item_id AND status <> (SELECT new_status FROM parent_status WHERE item_id = NEW.item_id);
END;
WITH RECURSIVE above(item_id, parent_id) AS (
    SELECT id, parent_item_id FROM items WHERE parent_item_id IS NOT NULL
    UNION
    SELECT a.item_id, i.parent_item_id FROM above a JOIN items i ON i.id = a.parent_id
    WHERE i.parent_item_id IS NOT NULL
)
INSERT INTO parent_status(item_id, old_status, reviewed)
SELECT p.id, p.status, p.kind <> 'epic' AND p.plan_path IS NOT NULL
FROM above a JOIN items p ON p.id = a.parent_id
WHERE p.kind IN ('epic','feature','nfr','change') AND p.status NOT IN ('done','cancelled')
GROUP BY p.id
HAVING sum(a.item_id = a.parent_id) = 0
ORDER BY count(*);
DROP TABLE temp.parent_status;
""",
    # 21: item_files.run_only: 1 = a test the task only runs, so it is not locked; every row the board has stays 0.
    "ALTER TABLE item_files ADD COLUMN run_only INTEGER NOT NULL DEFAULT 0 CHECK (run_only IN (0,1));",
    # 22: a sub-task's number 5.1 is stored as plan_task_number=5 and plan_sub_number=1, so Task 5.1 and Task 5.10
    # are two tasks of one plan; a finding's task number is split the same way. items is rebuilt with every row,
    # id, index and foreign key kept, and existing rows get plan_sub_number=0 (migrate() runs it with foreign keys off).
    _ITEMS_REBUILD.replace("risk IN ('low','high')", "risk IN ('low','medium','high')").replace(
        "status IN ('todo','in_progress','in_review','done','blocked')",
        "status IN ('todo','in_progress','in_review','in_qc','done','blocked','cancelled')").replace(
        "    level TEXT CHECK (level IN ('low','medium','high')),\n",
        "    level TEXT CHECK (level IN ('low','medium','high')),\n"
        "    plan_review TEXT CHECK (plan_review IN ('running','open','clean')),\n"
        "    plan_review_findings INTEGER,\n"
        "    plan_sub_number INTEGER NOT NULL DEFAULT 0,\n").replace(
        "UNIQUE (plan_path, plan_task_number)", "UNIQUE (plan_path, plan_task_number, plan_sub_number)"
    ).format(fill=", 0") + "\nALTER TABLE plan_review_findings ADD COLUMN sub_number INTEGER NOT NULL DEFAULT 0;",
    # 23: local off hours of a profile in which new work goes to another profile of its level.
    "ALTER TABLE profiles ADD COLUMN off_hours TEXT;",
    # 24: squad_settings accepts quota_stop (rebuilt: SQLite cannot alter a CHECK); every row is kept.
    f"""
CREATE TABLE squad_settings_new (
    id INTEGER PRIMARY KEY,
    key TEXT NOT NULL UNIQUE CHECK (key IN ('runner','base_branch','max_parallel','max_attempts','quota_threshold','account_pick','gate_slots','quota_refresh_minutes','quality_control_docker','quota_stop')),
    value TEXT NOT NULL,
    {_STAMPS}
);
INSERT INTO squad_settings_new(id, key, value, created_at, updated_at) SELECT id, key, value, created_at, updated_at FROM squad_settings;
DROP TABLE squad_settings;
ALTER TABLE squad_settings_new RENAME TO squad_settings;
""",
]

# Columns added to migration 4 while it is unreleased: (version, table, column, definition, fill SQL or None). A dev
# board that applied an earlier draft of that migration gets them on open, in this order, each followed by its fill.
# Empty this list when the migration is released.
_LATE_COLUMNS = [
    (4, "items", "level", "TEXT CHECK (level IN ('low','medium','high'))", None),
    (4, "agent_runs", "skills", "TEXT", None),
    # The draft's profiles were run by name: engineer-deep and reviewer were the strong ones.
    (4, "profiles", "level", "TEXT NOT NULL DEFAULT 'medium' CHECK (level IN ('low','medium','high'))",
     "UPDATE profiles SET level = 'high' WHERE name IN ('engineer-deep', 'reviewer')"),
    (4, "profiles", "position", "INTEGER NOT NULL DEFAULT 0",
     "UPDATE profiles SET position = (SELECT count(*) FROM profiles q"
     " WHERE q.role = profiles.role AND q.level = profiles.level AND q.id <= profiles.id)"),
    # Where a quota sample came from: a run's event (every sample before this column), a read, the usage endpoint.
    (4, "account_usage_samples", "source", "TEXT NOT NULL DEFAULT 'run' CHECK (source IN ('run','read','endpoint'))",
     None),
    # A profile turned off keeps its place but is never picked.
    (4, "profiles", "enabled", "INTEGER NOT NULL DEFAULT 1 CHECK (enabled IN (0,1))", None),
]


def _statements(script: str):
    """Split a migration into single statements (execute() takes one; executescript() would COMMIT early)."""
    buf = ""
    for line in script.splitlines(keepends=True):
        buf += line
        if sqlite3.complete_statement(buf):
            yield buf.strip()
            buf = ""
    if buf.strip():
        raise ValueError(f"incomplete statement in migration: {buf.strip()[:60]}")


def _applied(conn) -> set[int]:
    if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='schema_version'").fetchone():
        return set()
    return {r[0] for r in conn.execute("SELECT version FROM schema_version")}


def pending(conn) -> bool:
    """At least one migration is applied and a later one is not."""
    applied = _applied(conn)
    return bool(applied) and max(applied) < len(MIGRATIONS)


def migrate(conn) -> list[int]:
    """Apply every missing migration, each in its own BEGIN IMMEDIATE transaction; return the versions applied now.

    Foreign keys are off while a migration runs (a table rebuild drops a referenced table; the pragma is a no-op
    inside a transaction) and `PRAGMA foreign_key_check` must be empty before its COMMIT."""
    _check_not_newer(conn)
    fk_on = conn.execute("PRAGMA foreign_keys").fetchone()[0]
    conn.execute("PRAGMA foreign_keys=OFF")
    try:
        # A board on a draft of migration 4 is completed first: a later items rebuild copies with `SELECT *`.
        _add_late_columns(conn)
        _widen_stage(conn)
        return _migrate(conn) if len(_applied(conn)) < len(MIGRATIONS) else []
    finally:
        conn.execute(f"PRAGMA foreign_keys={'ON' if fk_on else 'OFF'}")


def _missing_late_columns(conn) -> list[tuple[str, str, str, str | None]]:
    applied = _applied(conn)
    return [(table, column, definition, fill) for version, table, column, definition, fill in _LATE_COLUMNS
            if version in applied and column not in {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}]


def _add_late_columns(conn) -> None:
    if not _missing_late_columns(conn):
        return
    conn.execute("BEGIN IMMEDIATE")
    try:
        # Asked again under the lock: another process may have added them meanwhile.
        for table, column, definition, fill in _missing_late_columns(conn):
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")
            if fill:
                conn.execute(fill)
        conn.execute("COMMIT")
    except BaseException:
        conn.execute("ROLLBACK")
        raise


def _widen_stage(conn) -> None:
    """A dev board that applied a draft of migration 4 has a stage CHECK without `waiting`: rebuild items."""
    def old():
        sql = conn.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='items'").fetchone()
        return 4 in _applied(conn) and sql is not None and "'waiting'" not in sql[0]
    if not old():
        return
    conn.execute("BEGIN IMMEDIATE")
    try:
        if old():   # asked again under the lock
            for stmt in _statements(_ITEMS_REBUILD.format(fill="")):
                conn.execute(stmt)
            broken = conn.execute("PRAGMA foreign_key_check").fetchone()
            if broken:
                raise sqlite3.IntegrityError(f"items rebuild breaks a foreign key: {tuple(broken)}")
        conn.execute("COMMIT")
    except BaseException:
        conn.execute("ROLLBACK")
        raise


def _check_not_newer(conn) -> None:
    from ...domain.errors import RootError
    applied = _applied(conn)
    if applied:
        db_version = max(applied)
        code_version = len(MIGRATIONS)
        if db_version > code_version:
            raise RootError(f"board.db is at schema v{db_version}, this omi-board knows v{code_version}: update omi-board")


def _migrate(conn) -> list[int]:
    done = []
    for version, script in enumerate(MIGRATIONS, start=1):
        if version in _applied(conn):
            continue
        conn.execute("BEGIN IMMEDIATE")
        try:
            if version in _applied(conn):  # another process applied it while we waited for the lock
                conn.execute("ROLLBACK")
                continue
            for stmt in _statements(script):
                conn.execute(stmt)
            broken = conn.execute("PRAGMA foreign_key_check").fetchone()
            if broken:
                raise sqlite3.IntegrityError(f"migration {version} breaks a foreign key: {tuple(broken)}")
            conn.execute("INSERT INTO schema_version(version) VALUES (?)", (version,))
            conn.execute("COMMIT")
        except BaseException:
            conn.execute("ROLLBACK")
            raise
        done.append(version)
    return done
