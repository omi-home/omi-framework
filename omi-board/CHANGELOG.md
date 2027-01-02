## 0.31.1 (2027-01-02)

### Fixes

- trust the first part of a plan path the repo holds
- a usage limit at the review never costs a second engineer run
- refuse plan paths that start with the repo's own folder

## 0.31.0 (2027-01-01)

### Features

- follow a command module to the tests of its registrar

### Fixes

- keep a half-fixed finding open and ask for proofs without a ruling
- start the test workers on Windows

## 0.30.0 (2027-01-01)

### Features

- stop new runs on a subscription at the quota threshold
- add the quota_stop setting

### Fixes

- leave out the designs of cancelled tasks in a plan review
- (F-363) drop the threshold clause from the Accounts note
- drop dead threshold-reset branch and tighten rest_of
- keep a sub-task in the repo of its group

### Other

- (F-356) share the profiles board helper
- (F-355) drop the unused default clock in profilesBoard

## 0.29.0 (2027-01-01)

### Features

- show and edit a profile's off hours in Settings
- pass by a profile in its off hours
- set a profile's off hours by command and web route
- keep off hours on a profile
- read the off hours of a profile

### Fixes

- quote off-hours rules as given and cover malformed parts

### Other

- cover off hours in a fixed non-UTC zone

## 0.28.0 (2027-01-01)

### Features

- hand a stopped item's work over to its sub-task
- import the sub-tasks of a plan
- files-check reads sub-tasks
- add an item with its files
- read sub-tasks in a plan
- store the number of a sub-task
- refuse a dependency cycle through a group
- refuse a dependency cycle through a group
- refuse a dependency cycle through a group
- show sub-tasks under their group
- a group's status follows its sub-tasks
- a task, bug or chore can hold tasks, one level

### Fixes

- a closed, split or handed over task keeps what it should
- address the review of hand-over
- address the review of sub-task import
- address the review of files-check sub-tasks
- address the review of sub-task plan parsing
- (F-337) skip delete warning on undecodable plan
- (F-333) show the clock on a waiting card
- let a group at stage done follow its sub-tasks
- log a group's stage reset
- sync a reopened group before its parent
- keep a finished task's status when it is no longer a group
- refuse any child on a moved item and dedupe move errors

### Other

- drop has_agent_runs from the items port protocol
- how to split a task or a bug
- list the hand-over command
- assert the message for malformed task numbers
- rely on is_group for the stage reset

## 0.27.0 (2027-01-01)

### Features

- lock only the files a task edits

### Other

- an edit after a task that only runs the file needs no dependency

## 0.26.0 (2026-12-31)

### Features

- quality control has its own flow
- a live sign carries a count
- add the delete command
- delete cancelled items and keep a record
- cancel a parent with its children
- move several items to a parent
- Ready and Waiting on the Kanban and in the filters
- a parent's status and progress on the page
- record a plan's review
- list and show say ready or waiting
- work out a parent's progress
- tell what an item waits for
- a parent's status follows its children
- store quality control, plan review and deleted items

### Fixes

- claim no review or quality control that never ran
- cover done and blocked quality steps, drop unused slot wait
- show the In QC pill only while a quality run is on
- address review of the delete command
- address review of the delete rules
- cancel a moved item by its old key
- cover unknown keys, cycles and move reason guard
- call the waiting-for-main reason needs main (F-330)
- hide the repo filter on the Feedback page (F-320)
- cover readiness branches and tidy snapshot test
- the upgrade sets a parent after every parent below it
- the upgrade closes a parent whose open child was moved (F-319)

### Other

- note that list --deleted takes no other filter (F-338)
- name the criterion count in onlySignsChanged
- pin the stopped quality pill
- keep DeletedItems.list off the Protocol until a use case names it
- normalize whitespace in the waiting card smoke check
- drop the dead containerDone filter check (F-329)
- list plan-review among top-level commands
- keep doc diff example in one span (F-317)
- tighten the parent status rule and drop unused constants
- former_item_id is also set by feedback adopt (F-323)

## 0.25.0 (2026-12-31)

### Features

- a page for feedback
- the web board gets the feedback
- moved reports leave the lists of work
- a plan's task names the feedback it fixes
- list, plan, join and dismiss feedback
- doc approve asks for a review of the plan
- files-check warns about a task that is too big
- a framework report gets its own key and makes no item
- doc list shows the review of a plan
- tables for feedback, and the old reports moved into them
- record and answer the review of a plan
- keep the reviews of a plan
- copy the board before an upgrade
- decide what a changed plan needs from its review

### Fixes

- a moved item blocks no task
- an unreadable old plan text and changes before round 2 need a review
- address the review of the feedback page
- address the review of moved items and adoption
- keep parent sync wiring in the entry layer
- read Fixes only where it is plan metadata
- address the review of feedback commands
- cover legacy approvals without a review row
- resolve report links in the LEFT JOIN of the report SELECT
- read the matched report before adding an occurrence
- address the review of plan review commands
- address the review of migration 18
- harden the pre-upgrade board copy and its notices
- answer the review of plan change detection

### Other

- simplify the non-answered review state branch
- a plan is reviewed before its approval
- put board-before-v<n> in backticks (F-309)
- how feedback is read and closed
- assert the feedback panel closes offscreen on view switch
- keep feedback detail out of the views ports
- drop the dead status check in adopt test (F-315)
- simplify the parent sync port
- use the add helper's kind and title parameters in idea tests
- drop unused transaction and guards in SqliteReports
- cover planned and worked-out done reports on repeat sightings

## 0.24.0 (2026-12-30)

### Features

- line up the quota rows and show the time left

### Fixes

- show the right dot and keep the error of an account that is off

## 0.23.0 (2026-12-30)

### Features

- tick every model at once and show when a quota resets
- add an OpenCode Go plan by pasting its key
- read the usage windows of an OpenCode Go plan

### Fixes

- show the date of a quota reset that is days away
- check the Go wizard step in the page smoke test and validate the built body
- suggest the Go quota source only for a Go base URL

### Other

- drop the unused API_GROUPS import from the settings page (F-287)
- a Go usage window that is not an object is skipped

### Not verified

- OMI-682.1: Before release, with a real key: one low task runs end to end on Go for each model the user picks; the board shows the three windows and the run's cost. (Accepted by the user: checked by hand on a trial board with a real OpenCode Go key, before OMI-696 and OMI-711 merged. One medium task each on hy4-flash, deepseek-v4.1-flash, glm-5.3 and muse-ember-1.1 merged; the board showed the three windows and each run's cost. The first deepseek-v4.1-flash run errored and the retry passed.)

## 0.22.2 (2026-12-27)

### Fixes

- every refusal reads the body away
- a refused write always gets its answer

### Not verified

- OMI-619.2: Everything works on Linux, macOS and Windows; stdlib only. (No macOS machine here; Linux checked, Windows checked in part under Wine. Accepted by the user on 2026-12-27.)

## 0.22.1 (2026-12-26)

### Fixes

- compute the plan path once on import (F-259)
- rail picks up a CLI account change in the smoke test (F-266)
- cards flash once per push, not on every redraw (F-268)
- right hint for a merge killed in its re-check (F-267)

## 0.22.0 (2026-12-25)

### Features

- show stopped tasks and slot waits
- store a sign of life per item

### Fixes

- redraw settings after a failed save, skip only on refresh
- refresh the rail and settings on a signs-only beat
- keep the page still when only a sign changes
- drop the unused elapsed import (F-263)
- keep a queued item's slot chip (F-262)
- keep queued/slot order and refresh the open panel on stale
- unpack the first wait event directly (F-251)
- guard the rework predecessor at the first event (F-250)
- import-plan no longer warns about closed tasks

### Other

- open the squad tab before the settings slider
- count closed-task warnings in import-plan (F-258)
- document the live commands (F-261)
- delete the unused localTipDateTime helper (F-264)
- cover the live guard branches and the state CHECK
- register the live command in the top-level list

## 0.21.0 (2026-12-25)

### Features

- the rules of omi-check in their own plugin

### Fixes

- count re-check rounds sent back through waiting
- show the gate row for a re-check
- show the steps a task really takes

### Other

- drop the stray strip assertion

## 0.20.2 (2026-12-25)

### Fixes

- keep a Files path that contains a space
- keep a Files path that contains a space
- keep a Files path that contains a space
- keep a Files path that contains a space

### Other

- stop a hung test by name after its own limit

## 0.20.1 (2026-12-24)

### Fixes

- drop the value-joined files-check form
- collapse joined quoted paths in files-check
- files-check finds tests that read a non-code file

### Not verified

- OMI-545.1: With the two tables above in a copy of minibox's settings, omi-check reports no `flat` and no `layers` violation for `identity` and `bff/admin`. (Accepted by the user: the agent cannot reach the real project. Checked by hand on a copy of its backend: 0 flat and 0 layers findings, and a planted forbidden import was reported. One of the two layer tables was written from the existing imports, because the spec does not give it.)

## 0.20.0 (2026-12-23)

### Features

- setting quality_control_docker

### Fixes

- keep the board skill within 80 lines

### Not verified

- OMI-517.6: With `quality_control_docker` on, `docker version` inside the quality control container shows the host's server, and a container started from there with a mount from the scratch folder sees its files. (checked by hand on real Docker Desktop (server 29.8.1, Windows) at 8e4b2ac, without a full quality control run by an agent)
- OMI-517.9: After a quality control run with Docker on, no container, volume or scratch folder of its throwaway workspaces is left, and a container that existed before is still there. (checked by hand on real Docker Desktop (server 29.8.1, Windows) at 8e4b2ac, without a full quality control run by an agent)

## 0.19.1 (2026-12-23)

### Fixes

- drain a refused body so the 413 answer arrives

### Other

- make two board and skills tests pass on Windows

## 0.19.0 (2026-12-22)

### Features

- one emoji-free quick review format with file, comma places and Verdict (OMI-472)

### Fixes

- open_board closes its connection when a step after connect raises
- _make_private reuses its first stat so a vanished file is ignored
- chmod failure on a file of this user is raised
- import dataclasses as a module import in test_refresh (F-216)
- one blank line before test_board_errors_is_a_locked_board (F-215)
- open a board whose db file is owned by another user (OMI-459)

## 0.18.2 (2026-12-22)

### Fixes

- an unread finding line beside nits stops the merge
- a finding on several lines stops the merge
- a locked board is not a quota error

### Not verified

- OMI-460.3: `golangci-lint version` works in the squad's Go image. (no Docker in the check environment; checked by hand: the Go layer built on the squad base image runs golangci-lint 2.16.0 as the agent user)

## 0.18.1 (2026-12-22)

### Fixes

- restore fetch in the right quota test (F-199)
- no blank line at the end of placing.py (F-203)
- quota test drops the needless wait and restores fetch (F-198, F-199)
- path strip stops once the path is allowed (F-195)
- refresh _fail is annotated NoReturn (F-170)
- import_setting docstring names entry/cli/settings_commands (F-126)
- check_profiles checks each profile fully in list order (F-123, F-125)
- _HISTORY lives in sqlite_settings, its only reader (F-120)
- plan_tasks no longer selects stage; F-143 was fixed in efa57f49 (F-143)
- delete it skips only before a backticked name after from (F-150)
- plan_tasks rows hold the stage (F-143)
- a module directly in the package gets the e2e reach check (F-173)
- delete it from a name is not a file delete (F-150)
- keep the payload comment on call (F-135)
- the focus ring of .who and .flow is no longer clipped (F-56)
- a finished probe repaints the History rail (F-61)

### Other

- place keeps its docstring (OMI-455)
- set, profile list and profile move skip the full show (OMI-393)
- close_parent kind rules come from items/domain/catalog (F-155)
- one blank line between kind_of and title_of (F-136)
- one place() in shared/domain/ordering (F-134)
- rename test_usage to usage_scan so a source module has no test file's name
- one report for a test that imports and reaches the module (F-174)
- delete it from cases and the notes class above the main guard (F-150)
- files-check names every kind of line and the json shapes (F-133)
- the History tab test follows refreshRail (F-61)
- settings actions call the api's call directly (F-135)

## 0.18.0 (2026-12-22)

### Features

- field-feedback intake with sanitizer and dedupe

### Fixes

- field feedback keeps run paths and redacts an unlabelled project's name
- redact URLs of any scheme and scp-form git remotes
- redact a POSIX path that follows a colon or slash
- restore the milestone real-repo test's own def line (F-172)

### Other

- occurrences reuses the report form's section scan

## 0.17.0 (2026-12-21)

### Features

- a gateway credential error moves the run to the next profile
- flag an api account that could have a quota source

### Fixes

- an unpinned profile whose subscriptions all rest says until when
- align pick_for's parameters and say low accounts come last (F-166)
- test that pick puts low accounts last, and say so in its docstring (F-165)
- finding match skips a nit whose fix names another file
- suggest_source parses the host without urllib, domain stays free of I/O imports
- test_pick low-account test lives in Pick, PickLow dropped (F-164)

### Other

- pick's --exclude cases move to the mirrored test_profile_commands

## 0.16.1 (2026-12-21)

### Other

- whole plugins pass the architecture rules
- architecture feature and check entry; drop omi_check
- shared package and layout feature

## 0.16.0 (2026-12-21)

### Features

- files-check flags e2e CLI tests whose commands reach a modified module

### Fixes

- isolate prepared e2e reachability scans
- harden e2e CLI reachability scan
- quota reads record every failure; one HTTP JSON helper for API readers

## 0.15.0 (2026-12-21)

### Features

- one quota view for the rail and Settings, with balances and a quota source
- read a HuyIDE key's token quota
- read a revid key's balance
- the squad skips an account at its minimum balance or past its expiry
- store and read balance quota samples
- accounts choose their quota source and a minimum balance

### Fixes

- keep quota imports lazy in CLI output
- null quota source is never low, refresh prints balances, no None source for a subscription
- treat an out-of-range HuyIDE time as absent
- normalise HuyIDE times to board stamps
- validate revid answer fields and account URL
- refuse a non-finite min_balance

### Other

- wait for quota setting persistence in browser smoke
- set quota source for balance pick coverage

## 0.14.0 (2026-12-20)

### Features

- a feature closes with its last child and reopens on a new one

### Fixes

- moving a child between features syncs both; QC tests follow the real close flow
- files-check prints caller findings

### Not verified

- OMI-394.5: Run the plan with the installed plugins (omi-board 0.13.0, omi-squad 0.10.0), never with this checkout. (Process constraint: main ran every hardening-2 task from the installed omi-squad 0.10.0 / omi-board 0.13.0 cache; the QC container cannot see the plugin cache. Accepted by the user 2026-12-20.)

## 0.13.0 (2026-12-20)

### Features

- files-check names callers of a changed function
- test and doc files outside Files are added to the task
- import-plan marks new tasks of a started plan ready
- files-check --fix adds flagged tests to Files

### Fixes

- call _leaf directly instead of a forwarding wrapper (F-128)
- lock before fix round, gate/fix held-path tests, restore stage assert (fix-2)
- lock before gate loop, clean import ready key (review-plan fixes)
- review-plan fixes for throughput
- deleted/remove-it match only the whole note
- an existing Modify file is never a dotted symbol
- check every Modify path exists; precise delete/move notes; split domain files
- add_tests returns inserted pairs (F-141)
- recheck a task's Files on develop before its engineer starts
- plugin prefix is the first segment; dedupe files add; seed old boards with SQL
- drop redundant stage lookup on import-plan ready marking
- browser gate image on reuse, collected-token rules, PlansRepo.closed_tasks
- bare approve warnings, port files_check repo, has_items use case

### Other

- account and profile writes skip the model catalog and quota readers
- load quota modules only in the commands that use them
- leftovers of OMI-380
- files-check --task filter and board client argv
- fixture plans name Modify files that exist
- register the new files command in the pinned command list
- SQL and profile check rules into their features
- browser smoke test of the board page

### Not verified

- OMI-367.1: Close the gaps that let this release cycle's bugs reach review: (Accepted by the user 2026-12-20: 367.1 is a plan constraint heading whose plan is not in the QC container (backlog OMI-387); 367.3 needs Docker in the QC container, and a fake-port pipeline run showed the uncollected stop reaching main. Every hardening-1 task passed gate and review.)
- OMI-367.3: A gate stop that needs main (workspace config) reaches main as a stop line, never as an engineer fix round. The scope stop (`OMI-n scope: ...`) is the pattern. (Accepted by the user 2026-12-20: 367.1 is a plan constraint heading whose plan is not in the QC container (backlog OMI-387); 367.3 needs Docker in the QC container, and a fake-port pipeline run showed the uncollected stop reaching main. Every hardening-1 task passed gate and review.)

## 0.12.0 (2026-12-16)

### Features

- files-check names step files missing from Files
- finding release --outside marks a finding that needs a file outside Files

### Fixes

- keep no-document errors on diff, supersede and --version
- restore document path checks and the partial settings save
- rename shared run-step and suffix helpers (F-119)
- repair settings page references, add panel render tests
- split events builders by responsibility (OMI-342 fix 2)
- repair web panel, hierarchy and main.js builders (OMI-342 fix 1)
- skip symlink escape case where it cannot be created (OMI-341 fix 2)
- review findings on web server split (OMI-341 fix 1)
- address views review findings (OMI-339)
- sort shared errors import after settings (F-124)
- add checks one profile, shape before lookup (OMI-338)
- import JSON keys and single profile check (OMI-338)
- review findings for profiles and settings (OMI-338)
- drop repeated returncode check (F-122)
- blank line before local imports group (F-110)
- compute model-catalog User-Agent lazily (F-5)
- documents fix-2 findings
- documents review findings
- refuse finding release --outside with --item in CLI only
- runs review findings
- findings review findings
- drop cross-use-case _dict, counts port, and one-line forwards
- restore epic template, cancel guard order and parent rules
- remove direct item adapter callers
- restore items tests and layering
- restore items tests and layering
- review findings - precedence, moved-test guard, imports and blanks
- dedupe hand-close guard and queued-row delete in set_fields (F-82)
- drop section divider in test_documents (F-80)

### Other

- web settings and quota modules, whole plugin guarded
- web board, filters and markdown modules
- web server under entry
- address CLI split review findings
- CLI per command group
- views feature
- profiles and settings features
- restore DPAPI/catalog comments dropped in move (F-6)
- move accounts-only tests to mirrored use-case tests (F-4)
- drop duplicated account tests from squad_config (F-2, F-3)
- move account CLI tests to e2e/accounts only (F-1)
- accounts feature
- quota feature, shared harness and provider catalogs
- plans feature
- documents feature
- runs feature
- findings feature
- milestones and coordination features
- remove generated bytecode
- fix items wiring callers
- update items test import
- items feature and wiring
- shared errors and sqlite adapters, architecture guard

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

