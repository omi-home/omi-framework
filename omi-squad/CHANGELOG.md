## 0.7.1 (2026-12-10)

### Fixes

- keep upgraded boards' defaults on; add a subscription without models
- import-setting leaves the file's profiles enabled
- no hard-coded model lists; accounts use fetched models

### Other

- fake_squad add_account gives models and turns default profiles on
- leave fake_squad.py out of this task

## 0.7.0 (2026-12-10)

### Features

- opencode harness adapter

### Fixes

- opencode error text on one line (F-49)
- opencode may use the run files outside the project
- files-check reads task files from the list, not one show each (F-46)
- next_tasks and _finish use TASK_KINDS
- one task-kind list; release clears a stale release group
- keep the release group; clear a stale review group; harness last in names
- container names carry the harness; on_home on the base image
- a finishing run keeps a running review-plan
- opencode ok needs a stop finish, first sessionID, session_gone needs the message
- a session resumes and is cleaned up on the harness that keeps it
- put a fresh build lock back without overwriting a new one (F-43)

### Other

- test_docker imports helpers before harness
- harness adapter interface

## 0.6.0 (2026-12-10)

### Features

- init refuses a plan whose Files miss a test
- reviewer slots follow max_parallel, gate slots follow gate_slots

### Fixes

- files-check src layouts, no board lock, per-repo findings
- suite log per verify command
- drop the test_release.py change, outside the task's Files (F-35)
- log full_suite per owner so concurrent suites keep their own log (F-35)

### Other

- put back the per-owner full_suite log test (F-35)

## 0.5.0 (2026-12-10)

### Features

- review medium-risk tasks with a medium reviewer

### Fixes

- take a stale build lock atomically and drop the old build folder
- lock the image build so two commands do not race
- pipeline docstring names medium-risk review (F-40)
- review-plan follow-ups for risk medium

### Other

- risk medium in plan and squad skills; web medium badge
- pin level medium where tests relied on the old fallback

## 0.4.0 (2026-12-09)

### Features

- base image ships pytest and pytest-xdist for parallel verify
- review-plan runs the full suite before the review
- gate runs only the verify commands covering the task's files
- gate, merge, release and clean on task groups
- agent steps in per-task containers
- per-task docker naming and lifecycle primitives

### Fixes

- account pick prefers subscriptions, spreads running runs; squad records the run before the container
- init refuses a plan task with no repo
- verify_entries rejects a malformed entry with a config error (F-30)
- review-plan runs its suite in its own container; covers matches folder entries
- one container_name for ensure and the gate stop
- container names carry the workspace label
- slots docstring says clean removes every lock (F-29)
- a Docker failure in post-merge cleanup no longer undoes the merged result
- pad the status assignee column to the role name width (F-28)
- run task containers with --init so docker stop ends them at once (F-27)
- on_home creates the session volume first
- home volumes carry no task label
- work volume named by workspace label

### Other

- test_tasks_of_plan passes --repo to import-plan
- gate comment names containers, not slots
- reviewer switch prepares the new container before resuming
- exec_ env loop no longer reuses the name parameter

## 0.3.0 (2026-12-08)

### Features

- run each task on a profile of its level
- record quota from stream-json, fail over on usage limits, quota stop
- pick an account per run and pass its secret by docker exec
- read squad settings and profiles from omi-board

### Fixes

- a run's merge clears a stale hand-queued flag
- hand-queued flag survives a requeue after a lost ff race (F-1)
- park hand-queued items whoever drains the queue
- align status columns for waiting rows (F-24)
- a failed hand-queued merge parks as conflict or gate_fail (F-3)
- merge parks only keys main queued from waiting (F-2)
- keep every stop when the board fails during a park (F-1)
- park items on infra errors and failed merges
- no waiting park for an infra stop before any run (F-25)
- print each stop line when its task stops
- status adds up skills per item in workspace.status (F-23)
- mark items that wait for main, no empty re-review
- low-level default profiles, level in pick answers
- accept design folders, init checks profiles can run
- init requires a high reviewer for the plan review
- re-review of a lost reviewer session starts fresh (F-15)
- keep the stderr on a stop line to one line
- keep sessions waiting tasks need, show and recover failed resumes
- gate scope accepts folder entries
- never read a weekday from the reset text's zone name
- resume across accounts, weekday resets, review recovery after infra
- never lose a finished run to a failed usage forward
- name the max_attempts setting in the pipeline docstring (F-12)
- name the max_parallel setting in the --wave help (F-11)

### Other

- skip named-zone reset test without zone data
- check status for a hand-queued item a live run drains (F-2)
- conflict/gate_fail row covers a live run draining a hand-queued item (F-3)
- gate streaming test sits with the manual gate tests (F-4)
- park-failure test tolerates the lock race between its two tasks (F-1)
- leftovers of OMI-95
- fix web, runs and hub tests for the low default profiles
- one fake_squad import in test_pipeline
- state the spike S2 result inline
- number run files with the shared helper
- keep the stream-json captures inside test_harness
- give the fake squad and hub tests a board account
- drop the squad section from the slots fixture

## 0.2.1 (2026-12-06)

### Fixes

- release stops the slots it started

## 0.2.0 (2026-12-06)

### Features

- release each changed plugin of a multi-plugin repo
- plan and design approval from the board

### Fixes

- one design check per dispatch, clearer plan-location error
- plugin release bumps from plugin.json and gives v* tags by version
- name a plan or design the board does not know
- dispatch checks the design with its own board

### Other

- expect the plan-location hint when a plan is missing
- cover plugin-mode release finish from the CLI
- doc_sync takes no paths, as the CLI does

