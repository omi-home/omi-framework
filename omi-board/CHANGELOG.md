## 0.11.0 (2026-12-15)

### Features

- an agent run with no price shows unpriced
- cancelled status, refused while an open task depends on the item
- edit --file sets an item's Files; quality control uses it
- warn when a plan step runs whole pytest files serially
- a plan task's Level below its Risk needs a reason
- warn when a plan step runs a whole test folder
- approving a plan refuses when its Files miss a test
- quality-control-engineer role with a seeded profile

### Fixes

- refuse a hand-set done while the squad works on the item
- a blocked task can be cancelled; cancelling dequeues it, never while merging
- review fixes for cancelled status (hub levels, active-stage cancel, containerDone, milestones)
- clarify reopen comment in older-board migration test (F-64)
- doc approve does not refuse a plan for tasks already done
- exit 2 only for edit --file type errors
- Run-step checks read bold step lines and commands on the step line
- never attach a finding whose fix needs a file outside the task
- collapsed sidebar rules stay in the sidebar
- refuse a board.db newer than this omi-board
- an item closed as done ends its stage and frees its file locks
- only an explicit --repo runs the approve Files check
- import-setting still fills a fresh board
- list quality-control seed on a fresh board
- validate and seed quality control profiles
- footer body after another tab opens it; one kind list
- profile dialog account select opens
- sync footer hidden state after remote open (F-54)
- history rail paints from one sequence

### Other

- the CLI imports web and network modules only in the commands that use them
- leftovers of OMI-251
- simplify doc approve snapshot handling
- drop unused name in migration rows check
- restore default profile indentation
- check dialog ids against the real markup

## 0.10.0 (2026-12-10)

### Features

- profile row in the workflow step tooltip

### Fixes

- wizard keeps a model-less subscription off
- wizard keeps the models unpinned profiles run
- import-setting hints that a model-less subscription is off; test the wizard's step-3 requests
- keep upgraded boards' defaults on; add a subscription without models
- import-setting leaves the file's profiles enabled
- no hard-coded model lists; accounts use fetched models
- detail panel stacks above sticky headers
- pass the quota threshold slider straight to srow (F-50)
- profile harness select lists installed harnesses

## 0.9.0 (2026-12-10)

### Features

- rail as one panel with Quota, Activity and History tabs
- squad workflow as a pinned footer with step tooltips
- turn a profile off
- squad settings as rows
- profiles board by level
- settings providers, accounts and harnesses as cards
- opencode harness, pin rule, run pricing
- settings tabs, accounts by provider, delete with confirmation
- settings and quota rail read the provider and harness registries
- quota refresh source and background poller

### Fixes

- footer focus ring and open animation, task kinds, rail history from the quota payload
- pin the Settings tab bar
- footer keeps focus, closed body inert, no overflow
- waiting steps have their own state
- footer class squadbar; one row per waiting task
- off profiles keep role, level, effort, harness and model checks
- delete unused viaOf (F-38)
- off profiles skip the model and pin checks
- profile moves and warnings skip off profiles; threshold slider range
- pick_for names profiles that are off in its error
- profile edit route accepts enabled; divider reads off
- runs without tokens stay unpriced; quota note separator
- quota card names the newest read's source; docs wording
- README says one max_tokens: 0 request for the quota refresh (F-48)
- no import cycle between providers and harnesses
- ASCII secret hint
- a failed quota read keeps a resting account's reason
- keep the quota poller alive on any error
- send omi-board User-Agent on model fetch

### Other

- cover the pin rule on off profiles
- README names account refresh, not probe
- provider and harness registries

## 0.8.0 (2026-12-10)

### Features

- files-check finds tests missing from a task's Files
- gate_slots setting

### Fixes

- files-check src layouts, no board lock, per-repo findings
- files-check prunes hidden and vendor folders, root scripts match any test, no second parse
- schema doc lists gate_slots and migration 7 (F-44)
- gate slots hint says at most max_parallel
- name migration 6 as a user of _ITEMS_REBUILD (F-39)

## 0.7.0 (2026-12-10)

### Features

- risk medium

### Fixes

- bind the held test port below 65536 so make_server's range stays valid (F-37)
- drop the redundant port inequality in test_port_fallback (F-36)
- review-plan follow-ups for risk medium
- Files check refuses only bullets; plan parse test runs in the gate

### Other

- risk medium in plan and squad skills; web medium badge
- pin level medium where tests relied on the old fallback

## 0.6.0 (2026-12-09)

### Features

- account pick select in Settings
- harness and account on their own coloured lines in the workflow
- migration 5 lets squad_settings store account_pick
- account_pick setting and _order (blocked: squad_settings CHECK lacks the key)
- show harness and account under model in the workflow
- settings history moves to a rail tab

### Fixes

- account pick prefers subscriptions, spreads running runs; squad records the run before the container
- import-plan fills or refuses a missing repo and refuses unknown Files bullets
- drop unused item panel history rules (F-31)
- narrow-screen settings history, item panel history style, via wraps
- hide done keeps real progress; docs top bar; filter dirty check
- squad strip shows one chip per running task
- export stepColumns from board.js and restore its test
- keep stepColumns inside app.js; board.js is outside the task files
- rework arc no longer shifts the pipeline steps; gate shows script once
- send no body in refused settings-write tests (F-26)
- agents by role, not seat number

### Other

- import-plan calls pass --repo now that a missing repo is refused
- test_coordination and test_store changes (outside the task's Files list)
- import-plan calls pass --repo now that a missing repo is refused
- port fallback test is parallel-safe
- note the pick race and reserved now in _order

## 0.5.0 (2026-12-08)

### Features

- quota rail; settings drops quota column
- filter bar with saved filters on kanban and hierarchy
- view filter model and saved filters
- exactKey in board.js
- left sidebar and slim top bar

### Fixes

- end-of-plan review fixes
- rework path arches above the steps
- kanban scrolls horizontally
- pin filters and table header on docs and findings

## 0.4.0 (2026-12-08)

### Features

- settings profiles grouped by level
- profile levels and pick by role and level
- task levels from plans
- show profiles pinned to an account that is off
- settings view for squad, accounts, quota and profiles
- fetch model names from the provider
- subscription quota samples, threshold pick and probe
- findings tab on the board page
- collapse finished containers in the hierarchy view
- settings write API with CSRF and Origin checks
- squad-config CLI and import from omi-setting.json
- squad config rules, protocols, account models and pick
- squad settings, accounts and profiles tables; DPAPI secret box

### Fixes

- only a gate round trip keeps the first waiting stop
- waiting keeps its first stop step and time
- waiting items show the step they stopped at
- low-level default profiles, level in pick answers
- README  agent-run add row lists --skills (F-20)
- README  edit row lists --level (F-19)
- README  add row lists --level (F-18)
- waiting stage for items that wait for main
- wrap the long add_item call in cli.py (F-22)
- say how to restore a missing required profile
- import-setting keeps a required profile the file leaves out
- drop the unreachable bad-base_url catch in provider_models (F-13)
- required profiles, rename keeps run history, pinned-off quota, clean secrets
- never follow a redirect with the provider secret (F-2)
- name a base_url without http(s) scheme instead of bad JSON (F-1)
- log the board's own failing line on a web 500
- probe via one messages call, rest on any limited window
- test a non-numeric Content-Length on settings writes (F-10)
- log an unexpected web write failure's type and line to stderr (F-9)
- answer 500 for a TypeError from squad_config, not 400 (F-8)
- refuse '/' in account and profile names on settings writes
- answer an unexpected settings write error with a 500 JSON body
- check JSON field types on settings writes
- refuse an empty stdin secret; accept --account none on profiles
- normalise rest times to UTC board stamps so pick compares them correctly
- reject non-decimal digits like ² in squad numbers as a board error
- make board backups owner-only off Windows
- log clearing or replacing an account secret in settings history
- type the DPAPI ctypes calls so 64-bit pointers are not truncated

### Other

- add stores item level (F-21)
- fix web, runs and hub tests for the low default profiles
- README for profile levels, waiting stage and pick by level
- squad settings, quota probe and model fetch
- clean an added account's secret once
- delete a spare profile in the settings route test
- cover openai-responses model fetch (F-3)
- check the probe route's transaction state while it runs
- keep the unittest main block at the end of test_web
- run import-setting only once omi-squad reads the board

## 0.3.1 (2026-12-06)

### Fixes

- body files may start with a UTF-8 BOM

## 0.3.0 (2026-12-06)

### Features

- Docs tab with versions and diff
- import-plan records its plan, spec and design
- doc sync, list, show, diff, approve, supersede
- documents and versions with sync

### Fixes

- store document text with LF line endings
- web migrates on start, design doc links, safe link hrefs
- refuse empty, '.' and '..' document path parts
- append-only document versions, changed by sha256

### Other

- documents migration test follows the migration count

