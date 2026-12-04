# omi-skills 0.5.0 (omi-squad phase A) Implementation Plan

> **For agentic workers:** Implement this plan task by task with the `execute` skill. Steps use checkbox (`- [ ]`) syntax for tracking: tick each step as it is done.

**Goal:** Move omi-skills' project config and state into the workspace folder `.omi/` (`.omi/omi-setting.json` section `skills`, `.omi/state/`), add per-app `verify`, refuse setup at a git repo root, and give plan tasks `Depends/Risk/Design` lines, still reading the old `.omi-skills.json` / `.omi-skills/` for this release.

**Architecture:** `omi_check/config.py` becomes the one place that knows where config and state live: it reads `.omi/omi-setting.json` → `skills`, else the legacy file, and exposes `state_dir(root)`. Everything else (store, Stop hook, SessionStart hook, db scripts, setup) asks it instead of building paths. `omi_setup.py` writes the new file (merging into one that holds other modules' sections) and gains `migrate`. No hook prints `AGENTS.md`: Claude Code 2.1.336 loads `.claude/AGENTS.md` itself (checked 2026-12-04).

**Tech Stack:** Python ≥ 3.11 stdlib only; unittest.

**Spec:** `<workspace>/docs/specs/2026-12-04-omi-squad-design.md`, sections 0 (phase A), 5 (decisions 4–6, 17), 6.1, 6.2, 6.3. Item 3 of 6.3 is dropped (no hook for AGENTS.md).

## Global Constraints

- `<workspace>` = `E:/Orgs/omi-home/workspaces/omi-framework-workspace`. Paths are relative to `<workspace>/omi-framework/omi-skills/` unless prefixed `<workspace>/`. Scratch work goes in the session scratchpad.
- Git root `<workspace>/omi-framework/`, branch **`develop`** (cut from `main` 91b8e67). Commit after each task. Never commit to `main`; push only in Task 7 after the user says release.
- New paths, verbatim: config `.omi/omi-setting.json`, section key `skills`; state folder `.omi/state/` holding `state.json`, `stop-guard`, `baseline.json`; no `.gitignore` written there (workspace is not shared, spec decision 6).
- File shape: `{"version": 1, "skills": {"apps": [...], "verify": [...], "ignore": [...], "mode": "block"}, ...other modules' sections}`. `version` absent or `1`; any other value is a config error. omi-skills never reads, changes or drops other top-level keys (`board`, `squad`).
- A settings file without `skills` means omi-skills is not opted in there (falls back to the legacy file if present, else hooks stay silent).
- Legacy `.omi-skills.json` + `.omi-skills/` still work in 0.5.0, unchanged in behaviour; when both exist the new file wins.
- Error messages keep the one-line shape `<file>: <where>: <what is wrong>`; `<file>` is the file actually read (`.omi/omi-setting.json: skills.apps[0]: ...` or `.omi-skills.json: apps[0]: ...`).
- Stdlib only; Windows 11 (Python 3.14, Git Bash, PowerShell 5.1) and Linux. Paths in output are POSIX.
- Skills in English; `SKILL.md` body under 120 lines; core rendered ≤ 3200 characters.
- Tests: `python -m unittest discover -s omi-skills/tests -v` from `<workspace>/omi-framework/` (104 pass before Task 1); all pass at the end of every task, and `python omi-skills/scripts/omi-check.py --root <workspace>` stays OK.

## Review Focus

1. Both `.omi/omi-setting.json` (with `skills`) and `.omi-skills.json` present: the new one is read, state goes to `.omi/state/`, nothing writes into `.omi-skills/` (Task 1, Task 2).
2. `.omi/omi-setting.json` holding only `squad`/`board`: hooks silent, omi-check prints "nothing to check", exit 0 (Task 1, Task 3).
3. `detect --write` into a settings file that already holds `squad`: `squad` kept byte-for-byte equal as JSON (Task 4).
4. `migrate` run twice, or with `.omi-skills/` missing some files: second run exits 1 with "nothing to migrate" and touches nothing; missing files are skipped, not errors (Task 4).
5. An app `verify` path with a space renders as `cd "my app" && npm test` (Task 3).

---

### Task 1: `config.py` reads `.omi/omi-setting.json`, legacy fallback, per-app `verify`

**Depends:** none · **Risk:** low

**Files:**
- Modify: `scripts/omi_check/config.py`
- Modify: `tests/helpers.py` (`make_project` writes the new layout by default)
- Create: `tests/test_config.py`

**Interfaces:**
- Produces (in `omi_check.config`):
  - `SETTINGS_PATH = ".omi/omi-setting.json"`, `STATE_DIR = ".omi/state"`, `LEGACY_CONFIG = ".omi-skills.json"`, `LEGACY_STATE_DIR = ".omi-skills"`. `CONFIG_NAME` is removed.
  - `App.verify: list[str]` (default `[]`).
  - `Config.source: str` — `SETTINGS_PATH` or `LEGACY_CONFIG`, whichever was read.
  - `load_config(root: Path) -> Config | None` (same contract: `None` = not opted in, `ConfigError` = invalid).
  - `state_dir(root: Path) -> Path` — `root/LEGACY_STATE_DIR` when the legacy file is the one `load_config` reads, else `root/STATE_DIR`. Does not create it.
  - `read_settings(root: Path) -> dict | None` — the parsed `.omi/omi-setting.json` or `None` when absent; `ConfigError` on invalid JSON / non-object top level / bad `version`.
- `make_project(tmp, config, files, legacy=False)`: `legacy=False` writes `.omi/omi-setting.json` as `{"version": 1, "skills": config}` (a `str` config is written verbatim as the whole file); `legacy=True` writes `.omi-skills.json` as today.

- [x] **Step 1: Write the failing tests** in `tests/test_config.py`:

```python
def test_reads_skills_section(self):
    root = make_project(self.tmp, {"apps": [{"path": "api", "stack": "go", "verify": ["go test ./..."]}]},
                        {"api/go.mod": ""})
    cfg = load_config(root)
    self.assertEqual(cfg.source, ".omi/omi-setting.json")
    self.assertEqual(cfg.apps[0].verify, ["go test ./..."])
    self.assertEqual(state_dir(root), root / ".omi" / "state")

def test_legacy_file_still_read(self):
    root = make_project(self.tmp, {"apps": [{"path": "api", "stack": "go"}]}, {"api/go.mod": ""}, legacy=True)
    self.assertEqual(load_config(root).source, ".omi-skills.json")
    self.assertEqual(state_dir(root), root / ".omi-skills")

def test_new_file_wins_over_legacy(self):          # Review Focus 1
    root = make_project(self.tmp, {"apps": [{"path": "api", "stack": "go"}]}, {"api/go.mod": "", "web/x": ""})
    (root / ".omi-skills.json").write_text('{"apps": [{"path": "web", "stack": "react"}]}', encoding="utf-8")
    self.assertEqual(load_config(root).apps[0].path, "api")
    self.assertEqual(state_dir(root), root / ".omi" / "state")

def test_settings_without_skills_is_not_opted_in(self):   # Review Focus 2
    root = make_project(self.tmp, '{"version": 1, "squad": {"maxParallel": 2}}', {})
    self.assertIsNone(load_config(root))

def test_errors_name_the_file_and_section(self):
    root = make_project(self.tmp, {"apps": [{"path": "nope", "stack": "go"}]}, {})
    with self.assertRaisesRegex(ConfigError, r"^\.omi/omi-setting\.json: skills\.apps\[0\]: path 'nope'"):
        load_config(root)

def test_bad_version_and_bad_app_verify(self):
    root = make_project(self.tmp, '{"version": 2, "skills": {"apps": [{"path": ".", "stack": "go"}]}}', {})
    with self.assertRaisesRegex(ConfigError, r"version 2 is not supported"):
        load_config(root)
    root2 = make_project(tempfile.mkdtemp(dir=self.tmp), {"apps": [{"path": ".", "stack": "go", "verify": "go test"}]}, {})
    with self.assertRaisesRegex(ConfigError, r"skills\.apps\[0\]: 'verify' must be a list of strings"):
        load_config(root2)
```

- [x] **Step 2: Run, see them fail.** `python -m unittest discover -s omi-skills/tests -p test_config.py -v` → errors on the missing names (`state_dir`, `source`).
- [x] **Step 3: Implement** in `config.py`. Legacy messages keep their current prefix (`.omi-skills.json: apps[0]: ...`); new ones prefix `.omi/omi-setting.json: skills.` before the field path. Version error text: `.omi/omi-setting.json: version 2 is not supported (expected 1)`. Update every other import of `CONFIG_NAME` (`cli.py`, `hooks/session_start.py`, `hooks/stop.py`, `omi_setup.py`) to use `cfg.source` where a config was read and `SETTINGS_PATH` where none was (cli "no config" line becomes `omi-check: no .omi/omi-setting.json (skills) in <root>; nothing to check`). Update `test_hooks.py::test_stop_reports_invalid_config` (or its current name, line ~98) to expect `.omi/omi-setting.json`.
- [x] **Step 4: Run all tests** → all pass (the existing suite now runs on the new layout through `make_project`).
- [x] **Step 5: Commit** `feat(omi-skills): read config from .omi/omi-setting.json (skills), legacy fallback`

### Task 2: state in `.omi/state/`, `.omi` never scanned

**Depends:** Task 1 · **Risk:** low

**Files:**
- Modify: `scripts/omi_check/store.py`, `scripts/omi_check/walk.py`, `hooks/stop.py`
- Modify: `tests/test_omi_check_baseline.py` (replace `test_state_dir_gitignore`), `tests/test_hooks.py` (stop-guard path)

**Interfaces:**
- Consumes: `state_dir(root)` from Task 1.
- Produces: `store.ensure_state_dir(root: Path) -> Path` creates `state_dir(root)` with parents and writes no `.gitignore`; `load_baseline`, `write_baseline`, `load_state`, `save_state` use it. `hooks/stop.py` guard file = `state_dir(root) / "stop-guard"`. `walk.IGNORED_DIRS` gains `".omi"`.

- [x] **Step 1: Write the failing tests**

```python
# test_omi_check_baseline.py — replaces test_state_dir_gitignore
def test_state_lives_in_omi_state(self):
    root = make_project(self.tmp, CFG, {"api/a.go": ""})
    run_main(["--root", str(root), "--write-baseline"])
    self.assertTrue((root / ".omi/state/baseline.json").is_file())
    self.assertFalse((root / ".omi/state/.gitignore").exists())
    self.assertFalse((root / ".omi-skills").exists())

def test_legacy_project_keeps_legacy_state(self):
    root = make_project(self.tmp, CFG, {"api/a.go": ""}, legacy=True)
    run_main(["--root", str(root), "--write-baseline"])
    self.assertTrue((root / ".omi-skills/baseline.json").is_file())
    self.assertFalse((root / ".omi").exists())

def test_omi_folder_not_scanned(self):
    # Catches: board.db, runs/ and hub/ under .omi reported as layout/naming violations.
    root = make_project(self.tmp, {"apps": [{"path": ".", "stack": "go"}]},
                        {"cmd/app/main.go": "", ".omi/squad/runs/OMI-1/BadName.go": ""})
    code, out = run_main(["--root", str(root)])
    self.assertEqual(code, 0, out)
```

In `test_hooks.py::test_stop_blocks_once_per_fingerprint` (and any test reading the guard), the guard path becomes `root / ".omi/state/stop-guard"`.

- [x] **Step 2: Run, see them fail.**
- [x] **Step 3: Implement.** `ensure_state_dir` uses `mkdir(parents=True, exist_ok=True)`; drop `LOCAL_FILES` and the `.gitignore` write; update the module docstring.
- [x] **Step 4: Run all tests** → all pass.
- [x] **Step 5: Commit** `feat(omi-skills): state in .omi/state, .omi never scanned`

### Task 3: SessionStart renders per-app `verify` and flags the legacy file

**Depends:** Task 1 · **Risk:** low

**Files:**
- Modify: `hooks/session_start.py`
- Modify: `tests/test_hooks.py`

**Interfaces:**
- Consumes: `Config.source`, `App.verify`, `LEGACY_CONFIG` from Task 1.
- Produces: `verify_commands(cfg) -> list[str]` in `hooks/session_start.py`: top-level `cfg.verify` first, then for each app each command as-is when `app.path == "."`, else `cd <path> && <cmd>`, the path in double quotes when it contains a space.

- [x] **Step 1: Write the failing tests** in `test_hooks.py`:

```python
def test_session_start_per_app_verify(self):   # Review Focus 5
    cfg = {"apps": [{"path": "api", "stack": "go", "verify": ["go test ./..."]},
                    {"path": "my web", "stack": "react", "verify": ["npm test"]}], "verify": ["make lint"]}
    root = make_project(self.tmp, cfg, {"api/cmd/api/main.go": "", "my web/src/App.tsx": ""})
    _, out = run_hook("session_start.py", root, "SessionStart")
    self.assertIn('make lint; cd api && go test ./...; cd "my web" && npm test', out)

def test_session_start_flags_legacy_config(self):
    root = make_project(self.tmp, CFG, FILES, legacy=True)
    _, out = run_hook("session_start.py", root, "SessionStart")
    self.assertIn("omi-skills: .omi-skills.json is deprecated; run omi_setup.py migrate", out)

def test_hooks_silent_with_other_modules_only(self):   # Review Focus 2
    root = make_project(self.tmp, '{"version": 1, "squad": {}}', {"main.go": ""})
    self.assertEqual(run_hook("session_start.py", root, "SessionStart"), (0, ""))
    self.assertEqual(run_hook("stop.py", root, "Stop"), (0, ""))
```

- [x] **Step 2: Run, see them fail.**
- [x] **Step 3: Implement.** Replace `"; ".join(cfg.verify)` with `"; ".join(verify_commands(cfg))`; the "no verify" branch tests `verify_commands(cfg)` instead of `cfg.verify`. When `cfg.source == LEGACY_CONFIG`, print the deprecation line (exact text above, then a newline) before the core. Update the module docstring to name `.omi/omi-setting.json`.
- [x] **Step 4: Run all tests** → all pass; `test_session_start_renders_core` still ≤ 3200 characters.
- [x] **Step 5: Commit** `feat(omi-skills): per-app verify in the always-on core; flag legacy config`

### Task 4: `omi_setup.py`: new file, per-app verify, repo-root refusal, `migrate`

**Depends:** Task 1, Task 2 · **Risk:** high (moves and deletes the user's config and state files)

**Files:**
- Modify: `scripts/omi_setup.py`
- Modify: `tests/test_omi_setup.py`

**Interfaces:**
- Consumes: `SETTINGS_PATH`, `STATE_DIR`, `LEGACY_CONFIG`, `LEGACY_STATE_DIR`, `read_settings` from Task 1.
- Produces:
  - `detect(root) -> {"config": <skills section>, "notes": [...]}`: per-app `"verify"` instead of path-prefixed top-level commands. Commands run inside the app folder: go `go test ./...`, python `pytest`, dotnet `dotnet test`, react/nextjs `npm test`. A root Makefile `test` target still gives top-level `"verify": ["make test"]` and no per-app verify. Apps without tests get no `verify` key (note kept). Top-level `"verify"` is `[]` otherwise.
  - `repo_root_error(root: Path) -> str | None`: message when `root/.git` exists: `omi-setup: <root> is a git repository root; install omi-framework in the workspace folder that holds it (for example <root.parent>)`.
  - `write_skills(root: Path, skills: dict) -> Path`: creates `.omi/` if needed; merges `{"version": 1, "skills": skills}` into an existing settings file keeping every other key; raises `ValueError` when the file already has `skills` or `LEGACY_CONFIG` exists (message names the file; for legacy: `run migrate first`).
  - `migrate(root: Path) -> list[str]`: legacy config → `skills` section via the same merge; each of `state.json`, `stop-guard`, `baseline.json` present in `.omi-skills/` moved to `.omi/state/`; then deletes `.omi-skills.json`, `.omi-skills/.gitignore`, and `.omi-skills/` if empty. Returns one line per action (`moved .omi-skills/baseline.json -> .omi/state/baseline.json`). Raises `ValueError("nothing to migrate")` when there is no legacy file, and the `write_skills` error when the target already has `skills`, before touching any file.
  - CLI: `detect --write` and `migrate` (new command choice) print `repo_root_error` to stderr and return 2 at a repo root; a `ValueError` prints `omi-setup: <message>` and returns 1.

- [x] **Step 1: Write the failing tests** in `test_omi_setup.py`:

```python
def test_detect_per_app_verify(self):
    root = make_project(self.tmp, None, {"api/go.mod": "", "api/x_test.go": "", "web/package.json":
        json.dumps({"devDependencies": {"react": "19"}, "scripts": {"test": "vitest"}})})
    cfg = omi_setup.detect(root)["config"]
    self.assertEqual(cfg["verify"], [])
    self.assertEqual({a["path"]: a.get("verify") for a in cfg["apps"]},
                     {"api": ["go test ./..."], "web": ["npm test"]})

def test_write_merges_and_never_overwrites(self):   # Review Focus 3
    root = make_project(self.tmp, '{"version": 1, "squad": {"maxParallel": 3}}', {"go.mod": ""})
    self.assertEqual(omi_setup.main(["detect", "--root", str(root), "--write"]), 0)
    data = json.loads((root / ".omi/omi-setting.json").read_text(encoding="utf-8"))
    self.assertEqual(data["squad"], {"maxParallel": 3})
    self.assertEqual(data["skills"]["apps"], [{"path": ".", "stack": "go"}])
    self.assertEqual(omi_setup.main(["detect", "--root", str(root), "--write"]), 1)

def test_refuses_repo_root(self):
    root = make_project(self.tmp, None, {"go.mod": "", ".git/HEAD": "ref: refs/heads/main\n"})
    self.assertEqual(omi_setup.main(["detect", "--root", str(root), "--write"]), 2)
    self.assertFalse((root / ".omi").exists())

def test_migrate_moves_config_and_state(self):
    root = make_project(self.tmp, {"apps": [{"path": ".", "stack": "go"}], "mode": "warn"},
                        {"go.mod": "", ".omi-skills/baseline.json": '{"version": 1, "violations": []}',
                         ".omi-skills/.gitignore": "state.json\n"}, legacy=True)
    self.assertEqual(omi_setup.main(["migrate", "--root", str(root)]), 0)
    data = json.loads((root / ".omi/omi-setting.json").read_text(encoding="utf-8"))
    self.assertEqual(data, {"version": 1, "skills": {"apps": [{"path": ".", "stack": "go"}], "mode": "warn"}})
    self.assertTrue((root / ".omi/state/baseline.json").is_file())
    self.assertFalse((root / ".omi-skills.json").exists())
    self.assertFalse((root / ".omi-skills").exists())

def test_migrate_twice_touches_nothing(self):   # Review Focus 4
    root = make_project(self.tmp, {"apps": [{"path": ".", "stack": "go"}]}, {"go.mod": ""}, legacy=True)
    self.assertEqual(omi_setup.main(["migrate", "--root", str(root)]), 0)
    before = (root / ".omi/omi-setting.json").read_bytes()
    self.assertEqual(omi_setup.main(["migrate", "--root", str(root)]), 1)
    self.assertEqual((root / ".omi/omi-setting.json").read_bytes(), before)
```

Update `test_makefile_test_wins_and_write_never_overwrites` to read `.omi/omi-setting.json` → `["skills"]`.

- [x] **Step 2: Run, see them fail.**
- [x] **Step 3: Implement.** Write JSON with `indent=2, ensure_ascii=False` plus a trailing newline. Move files with `os.replace` (same volume). Update the module docstring and the `--write` help text to name `.omi/omi-setting.json`.
- [x] **Step 4: Run all tests** → all pass.
- [x] **Step 5: Commit** `feat(omi-skills): setup writes .omi/omi-setting.json, per-app verify, migrate, refuse repo root`

### Task 5: plan template gains `Depends`, `Risk`, `Design`

**Depends:** none · **Risk:** low

**Files:**
- Modify: `skills/plan/SKILL.md` (task template, after the `**Files:**` block; one rule line under "Tasks and steps")
- Modify: `tests/test_skills.py`

Template lines, verbatim (machine-read later by `omi_board.py import-plan`):

```markdown
**Depends:** Task 2, Task 3 (or `none`) · **Risk:** low | high
**Design:** `docs/design/<feature>/<screen>.html` (UI tasks only; omit otherwise)
```

Rule line: `Risk is high when the task touches auth, money, schema or migrations, concurrency, or input from outside; Depends lists the tasks whose output this one consumes; tasks sharing a file depend on each other.`

- [x] **Step 1: Write the failing test**

```python
def test_plan_template_has_squad_lines(self):
    text = (SKILLS / "plan/SKILL.md").read_text(encoding="utf-8")
    for term in ("**Depends:**", "**Risk:** low | high", "**Design:**"):
        self.assertIn(term, text)
```

- [x] **Step 2: Run, see it fail.**
- [x] **Step 3: Edit the template.**
- [x] **Step 4: Run all tests** → all pass (body still under the line limit).
- [x] **Step 5: Commit** `feat(omi-skills): plan tasks carry Depends, Risk, Design`

### Task 6: docs, db scripts' messages, version 0.5.0

**Depends:** Task 1–5 · **Risk:** low

**Files:**
- Modify: `scripts/omi_db_docs.py:82,99`, `scripts/omi_db_entry.py:48` (messages name `.omi/omi-setting.json`)
- Modify: `skills/setup/SKILL.md` (description and steps 1, 3: the file is `.omi/omi-setting.json`, section `skills`; step 1: a legacy `.omi-skills.json` → offer `<omi-setup> migrate`; step 3: at a git repo root, stop and tell the user to open Claude Code in the workspace folder), `skills/setup/references/config.md` (file shape with `version`/`skills`, `apps[].verify` row, state in `.omi/state/` with no `.gitignore`, never-scanned list gains `.omi`, legacy paths read until 0.6.0), `skills/backend/SKILL.md:23`, `skills/database/SKILL.md:26`, `skills/execute/SKILL.md:94` (`.omi/omi-setting.json`)
- Modify: `README.md` (opt-in file, install in the workspace folder not the repo root, `migrate` row in the scripts table, exit `2` wording), `<workspace>/omi-framework/README.md` (opt-in file name; "install in the workspace folder that holds your repos"), `.claude-plugin/plugin.json` (`0.5.0`)

- [x] **Step 1: Edit.** `grep -rn "\.omi-skills" skills scripts hooks README.md ../README.md` afterwards lists only legacy-fallback code and the "legacy paths" note in `config.md`.
- [x] **Step 2: Run all tests and omi-check** → all pass; `python omi-skills/scripts/omi-check.py --root <workspace>` → `omi-check: OK (0 in baseline)`.
- [x] **Step 3: Commit** `docs(omi-skills): .omi/omi-setting.json everywhere; release 0.5.0`

### Task 7: release and workspace migration (needs the user)

**Depends:** Task 6 · **Risk:** high (push, release, rewrites the workspace's own config)

- [x] **Step 1: Ask the user to say "release".** Then push `develop` to origin, and open the PR `develop → main` with `gh pr create --base main --head develop` (body: changes of 0.5.0 and the test run line). Stop until the user has merged it on GitHub.
- [x] **Step 2: After the merge:** `git tag v0.5.0 origin/main && git push origin v0.5.0`; `git switch develop && git merge --ff-only origin/main` (or a merge commit if not fast-forward) and push `develop`.
- [x] **Step 3: Update the installed plugin in `<workspace>`:** `claude plugin marketplace update omi-framework` and `claude plugin update omi-skills@omi-framework --scope project`.
- [x] **Step 4: Migrate the workspace:** `python <installed 0.5.0>/scripts/omi_setup.py migrate --root <workspace>` → lines show `.omi-skills.json` → `.omi/omi-setting.json` and `state.json` moved; then omi-check → `OK`.
- [x] **Step 5: Fresh-session check** from `<workspace>` in Git Bash: `MSYS_NO_PATHCONV=1 claude -p --max-turns 1 "Quote the 'Project:' line and the omi-check command from your conventions."` → shows `sandbox/api/ (go, postgres)` and `--root "E:/Orgs/omi-home/workspaces/omi-framework-workspace"`, no deprecation line. Record the result in README "Verified" (commit on `develop`).
