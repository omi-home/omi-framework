## 0.33.0 (2027-01-02)

### Features

- detect and scaffold a TypeScript API

### Fixes

- no lost fix round after a usage limit, public/ free in plans
- no engineer before a gate the review already passed
- a usage limit at the review never costs a second engineer run
- a draft review blocks no release
- go on where a usage limit stopped the task

### Other

- state the proof request's infra-stop shortcut

## 0.32.0 (2027-01-01)

### Features

- name the file of a repeated risk
- ask for missing proofs before the review
- check the acceptance criteria in a plan review

### Fixes

- keep a half-fixed finding open and ask for proofs without a ruling
- read a fixed finding as closed and clear the open nits
- start the test workers on Windows

## 0.31.0 (2027-01-01)

### Features

- give the plan review the plan's designs

### Fixes

- leave out the designs of cancelled tasks in a plan review
- end a killed run at a split and refuse a split across repos

### Other

- (F-364) note a killed run's end in split's docstring

## 0.30.0 (2027-01-01)

### Features

- say when a profile is back from its off hours and how to run now

### Other

- (F-349) share the group/sub-task recheck set-up

## 0.29.0 (2027-01-01)

### Features

- split a stopped task and keep its work
- refuse to run a group
- look through a group to its feature
- start sub-tasks, never their group

### Fixes

- a closed, split or handed over task keeps what it should
- check the design and pass on open findings at a split
- address the review of OMI-814
- address the review of group look-through
- address the review of sub-task init

### Other

- how to split a task or a bug
- fix features_since docstring (F-343)

## 0.28.0 (2027-01-01)

### Features

- next offers a task that only runs a locked test

### Fixes

- let the agent write to OpenCode's temp folder
- check a feature in review whose tasks are released
- write each criterion on one line in criteria.md
- count a deleted feature's row for the one that shares it
- give the first OpenCode run of a container its cost
- read a plan finding that names its task

### Other

- call the returned list "the warnings" (F-325)

## 0.27.0 (2026-12-31)

### Features

- quality control tells how far it is
- review-plan reports to the parent
- quality control sets each parent's status
- a parent's status follows its children

### Fixes

- accept keeps a shared criterion's id, and a deleted key is refused
- carry run notes when the final done move fails
- address review of review-plan reporting
- reuse a stored suite result in review-plan (F-294)
- no parent is done when develop moved during quality control
- a failed accept leaves the report unchanged
- name the feature statuses quality control takes (F-327)

### Other

- raise the earlier error inside quality control check
- list quota and infra in review-draft stops (F-318)

## 0.26.0 (2026-12-31)

### Features

- change the engineer profile after two failed rounds
- add the command review-draft
- review a plan before its approval
- doc approve asks for a review of the plan
- a framework report gets its own key and makes no item

### Fixes

- name removed tasks in the round 2 request
- review-draft builds its image and keeps a recorded review
- charge the profile of the last ok engineer run
- keep the previous profile charge on a named infra round
- address the review of review-draft
- block a plan review that cannot be read whole

### Other

- fix the round 2 review example
- a plan is reviewed before its approval
- choose the profile after failed rounds
- cover design copies in review-draft
- drop the duplicate recover test (F-307)
- use the real collect in rescue tests (F-306)

## 0.25.0 (2026-12-31)

### Features

- init shows what the plan check could not check

### Fixes

- resume a silent OpenCode stream that ends in a read timeout
- a cut-off quality control keeps every row it can
- a ruling omi-lint refuses goes back to the engineer
- a task's own finding is not listed again
- resume an OpenCode run whose stream went silent
- gate goes on from a finished report
- only whole closing words mark a previous finding fixed
- a finding marked fixed does not stop the task
- a re-review after a rebase reads the right commits
- an error OpenCode recovered from does not fail the run
- a Go app may declare layers beside internal

### Other

- _silent_error docstring names its last non-error event
- comments cover a silent run too (F-308)
- drop the always-true error check in _unavailable_events (F-302)
- sample plans follow the Go layout

## 0.24.0 (2026-12-30)

### Features

- run the whole suite once after the merges
- limit the CPUs of a gate and show its time
- the gate runs the tests of the task's files

### Fixes

- compare a Files folder with the app path inside the repo (fix-1)
- a red suite runs again
- a bad setting keeps the stops of a run
- a listed helper no longer runs the whole suite
- clean the suite group after an infra error
- complete the suite-after-merge idle loop
- refuse a bad Docker CPU count and keep the slow gate line once
- handle renames, non-ASCII paths and wildcard tests folders
- keep a linter's fence from closing the gate's code block (F-284)

### Other

- drop the unused error variable (F-292)
- leftovers of OMI-734
- set OMI_LINT_DIR once per fake squad (F-290)
- fix the job runner's environment and cover FakeSquad.exec_
- the tests run the job scripts in their own process
- the tests call the board in their own process

## 0.23.0 (2026-12-30)

### Features

- run OpenCode Go accounts and move on at their limit

### Fixes

- a run's last clean names what its first Compose clean left
- delete the Compose retry across commands
- read the retry list of the run's file without a catch-all
- the Compose retry list removes only the names on it
- a record leaves out what an unlisted project made
- the Compose retry list lives in the run's file
- a run that stops before its agent keeps the last report
- a Compose leftover the run made is tried again by the next run
- every unfinished quality control run leaves a partial report
- a shared criterion follows every feature it stands for
- a Compose cleanup keeps what was there before the run
- quality control keeps its rows at the time limit
- a new quality control run removes the last one's Compose stacks
- a plan names the criteria it covers
- the packet, the gate and the reviewer follow omi-lint's rulings
- a stopped git am is no rebase for finish (F-285)
- a push in a stopped rebase commits no conflict markers (F-285)
- the images ship Docker Compose and the pinned package manager
- a usage-limit move keeps uncommitted work
- only a Go account turns the Go limit plugin on

### Other

- an empty record object or list is no record
- put quality control's stdlib import first
- the engineer role runs omi-lint after writing the report

### Not verified

- OMI-682.1: Before release, with a real key: one low task runs end to end on Go for each model the user picks; the board shows the three windows and the run's cost. (Accepted by the user: checked by hand on a trial board with a real OpenCode Go key, before OMI-696 and OMI-711 merged. One medium task each on hy4-flash, deepseek-v4.1-flash, glm-5.3 and muse-ember-1.1 merged; the board showed the three windows and each run's cost. The first deepseek-v4.1-flash run errored and the retry passed.)

## 0.22.0 (2026-12-27)

### Features

- a linter's refusal shows its last lines
- the gate reports added lines no test runs (OMI-534)
- the review request names what omi-lint already checked

### Fixes

- a resumed Claude Code session keeps its profile's model
- a Claude Code run moves on when its model is down
- the review request does not ask the reviewer to run linters
- a model-down move keeps the uncommitted work
- a model-down stop read back by collect names the model (F-275)
- fix builds the image before it locks (F-222)
- the packet asks for a fitting commit type
- a model that is down moves the run to another profile

### Other

- read the cleanup notes from the warnings port (F-277)
- one source for the lint job and the uncounted stops
- use cases warn through a port
- one rule for resuming a round (F-242)

### Not verified

- OMI-619.2: Everything works on Linux, macOS and Windows; stdlib only. (No macOS machine here; Linux checked, Windows checked in part under Wine. Accepted by the user on 2026-12-27.)

## 0.21.0 (2026-12-26)

### Features

- violations return to the engineer before the gate
- the gate runs omi-lint check --task

### Fixes

- the engineer knows which omi-lint lines may stay

### Other

- an infra stop of a lint return is not counted
- the image tests expect the engineer's new verify line
- a dispatched run folder also holds lint.json

### Not verified

- OMI-602.2: Everything works on Linux, macOS and Windows; stdlib only. (Accepted by the user 2026-12-27: no macOS machine to check on. Linux passed; Windows passed with Windows Python under Wine; standard library only.)

## 0.20.1 (2026-12-26)

### Fixes

- reuse clone() in the tag tests (F-256)
- one _ports() for the agents wiring (F-269)
- release finish no longer needs Docker

## 0.20.0 (2026-12-25)

### Features

- sign the items a command works on

### Fixes

- sign a queued key without parking it
- keep the page still when only a sign changes
- open the live-signs beat gates on failure too (F-265)
- make the live-signs beat order certain, open every gate
- drop the duplicate live-signs stop test
- wait for one write by count, clear outside the condition
- free the drain live lock in a finally, stop waiting on one write
- ungarble the sibling comment (F-260)
- assert the unused gate stop is None (F-253)
- say a rescued round's infra is uncounted (F-249)
- name a plugin folder variable that points nowhere
- import Git at the top (F-257)
- push the host's tags to the hub
- playwright-cli uses the image's own Chromium

## 0.19.0 (2026-12-25)

### Features

- one command for the rules
- the gate runs omi-lint
- the rules of omi-check in their own plugin

### Fixes

- find omi-lint from a subfolder
- bare command exits 2 and forwards check argv
- delete the test that cannot fail (F-248)
- return the gate stop in the saved-excuse tests (F-232)
- reuse _gate's setup in the saved-excuse tests (F-232)
- drop the unused sort in content_digest (F-246)

### Other

- pin the image tag and assert the install command
- assert no stop on a rebase conflict
- plan_check without omi-lint raises ConfigError

## 0.18.1 (2026-12-25)

### Fixes

- give Claude Code agents the conventions of the workspace
- a rescued round is never counted (fix-2)
- rerun an infra-parked round with its parked count (fix-1)
- name a command that really resumes an infra stop
- hash each file entry of the digest as its own pair
- put the content of skills and jobs into the image tag
- pack the role core without eating the next line, assert the packed core in the image test
- tell agents in containers to leave the full suites to the gate
- recover a fixing infra task before gating it
- resume a parked infra task from gate, keep detached slots safe
- push unpushed engineer work before a task branch is reset

### Other

- quote the packed SessionStart path and compare whole hooks files
- pass the named command path to fix (F-247)
- pin the gate guard for a conflict-parked merging task (F-243)
- drop the unused fix_file parameter of _parked_infra (F-244)
- stop a hung test by name after its own limit
- pin the gate guards for parked infra tasks

## 0.18.0 (2026-12-24)

### Features

- the declared layers in the task packet
- the reviewer checks the project constraints
- project constraints in every task packet

### Fixes

- retry a start that fails while OpenCode creates its database
- tidy the layout refusals from the end-of-plan review (fix-1)
- no import and no table gets around the declared layers
- name the unknown-pure-layer check in the comment (F-241)
- packet layout refuses tables omi-skills would refuse
- a spaced break is not a list item (F-236)
- indented lines no longer stop the list walk-back
- a wrapped list or quote is not a setext heading
- align the gate-log continuation indent with develop (F-234)
- a heading or indented line is not a setext heading
- a contradiction with the project constraints always reaches the user
- tighten q severity assertion (F-233)
- enforce q review stops (F-1)
- tighten constraints regression tests
- harden project constraints parsing
- remove duplicated agent error prefix (F-230)
- save the gate excuse before the rebase
- the gate remembers the files its findings excused
- name a file with two findings once in the gate suffix
- the gate excuses what a finding asks to remove
- retry an opencode start on a locked database
- compare patches in review and read the merge range after the re-gate
- gate the rebased branch and re-review only the task's Files

### Other

- one predicate for list-or-quote paragraphs
- how to keep a plan and the project constraints in agreement
- subtract the excused loss plainly
- name the net-gain tests for what they catch
- a shortcut loss in an excused file must fail the test

### Not verified

- OMI-545.1: With the two tables above in a copy of minibox's settings, omi-check reports no `flat` and no `layers` violation for `identity` and `bff/admin`. (Accepted by the user: the agent cannot reach the real project. Checked by hand on a copy of its backend: 0 flat and 0 layers findings, and a planted forbidden import was reported. One of the two layer tables was written from the existing imports, because the spec does not give it.)

## 0.17.0 (2026-12-23)

### Features

- quality control leaves nothing behind on the host's Docker
- quality control can use the host's Docker
- engineers prove that tests fail without the code

### Fixes

- leave the run's own throwaway resources out of the Docker changes (F-228)
- a workspace path with a comma stays one --mount field (F-227)
- the proof request of a recovered run uses run --profile (F-226)
- a proof request that never ran is asked again (F-225)
- mark a gone resource of this workspace in the Docker changes
- a plan review asks no proof
- a second quality control cannot touch a running one
- the squad skill explains Docker changes for every stop
- run --profile resumes a killed run on that profile (F-223)

### Not verified

- OMI-517.6: With `quality_control_docker` on, `docker version` inside the quality control container shows the host's server, and a container started from there with a mount from the scratch folder sees its files. (checked by hand on real Docker Desktop (server 29.8.1, Windows) at 8e4b2ac, without a full quality control run by an agent)
- OMI-517.9: After a quality control run with Docker on, no container, volume or scratch folder of its throwaway workspaces is left, and a container that existed before is still there. (checked by hand on real Docker Desktop (server 29.8.1, Windows) at 8e4b2ac, without a full quality control run by an agent)

## 0.16.1 (2026-12-23)

### Fixes

- quality control comments no longer name slots._stale (F-218)
- a review after a dead re-review names main's answer (F-221)
- rescue pushes the task branch when another is checked out
- the gate stops a killed command's gate job first
- run recovers a killed command's item instead of dispatching
- a refused fix leaves no message in the run folder
- gate refuses an item another live command runs
- a review of an unchanged head still reads main's answer
- the engineer's test flags follow the project's stack
- a re-review puts previous findings before the verdict
- a re-review reads main's answer to its findings
- the gate refuses a branch with no changes
- a rescue on a detached HEAD fails, never "nothing to push"
- rescue work without a container and mid-rebase
- recovery pushes the work of a killed command first
- a failing slot file write or unlink frees the slot
- a killed command's slot is free at once

### Other

- two tests pass on Windows
- run recovers an item a refused retry left at fixing
- numbered_file is public, rescue uses it too
- a failed slot lock test kills its holder

## 0.16.0 (2026-12-22)

### Features

- resume prompt tells engineer and reviewer to reread the task packet
- one emoji-free quick review format with file, comma places and Verdict (OMI-472)
- a finding the engineer reports already fixed is dismissed (OMI-451)

### Fixes

- the task packet shows the board's Files
- already fixed ruling matches with trailing text (OMI-451)
- review and fix round rebuild the task packet from the board (OMI-471)
- bug files match a path whatever its prefix; plan criteria computed once
- quality control reads whole criteria, plan criteria and files cells (OMI-478)

## 0.15.0 (2026-12-22)

### Features

- golangci-lint in the Go image

### Fixes

- an unread finding line beside nits stops the merge
- a finding on several lines stops the merge
- go image hash pin follows the reverted PATH line (F-209)
- test_images checks only the version line, import re at module top (F-210, F-211)
- go image PATH without /usr/local/bin (F-209)

### Not verified

- OMI-460.3: `golangci-lint version` works in the squad's Go image. (no Docker in the check environment; checked by hand: the Go layer built on the squad base image runs golangci-lint 2.16.0 as the agent user)

## 0.14.1 (2026-12-22)

### Fixes

- files_check docstring lists caller findings (F-204)
- browser_command docstring says a - in the path is doubled (F-200)
- resume prompt names the report by role (OMI-452)
- setup ConfigError keeps the real import cause (F-191)
- resume docstring has no line over 115 characters (F-162)
- run computes unreleased tasks once and features_since takes the list (F-158, F-159)
- open quality-control bugs match the exact title from bugs.py (F-157)
- browser log names escape a dash in the path (F-197)
- plan refusal header says files, not tests (F-149)
- sync raises DirtyHost and init catches it (F-146)
- review-plan says no blocking findings, nits are on the board (F-142)
- files_check docstring names step-file findings (F-133)
- fast_forward lives on Git, HostGit is gone (F-97)
- browser image drops the apt index (F-73)
- drain parks a failed merge its dead owner never read (F-84)
- each browser file gets its own gate log (F-140)
- one removed shortcut: marker reads singular (F-192)

### Other

- say once how a browser log is named (F-207)
- gate expects the dash-escaped browser log names (F-197)
- rename the labelled-project redact test to say what it checks (F-196)
- resume rules move to workspace/domain/resume (F-152)

## 0.14.0 (2026-12-22)

### Features

- agents report framework issues; collect forwards them to the framework board
- framework-feedback skill, always-on line and setup command

### Fixes

- field feedback keeps run paths and redacts an unlabelled project's name
- an odd framework board answer costs only its block
- main deletes a refused framework issue once it filed it

## 0.13.0 (2026-12-21)

### Features

- a gateway credential error moves the run to the next profile
- the gate refuses lost comments and shortcut markers

### Fixes

- run the auto-added lock case at start=fix so it guards the in-loop rerun (F-194)
- restore the dropped _Containers docstring on remove_group
- the named fix command uses the host path and profile; an in-loop lock names gate
- a lock conflict names the refused command to rerun
- locked_stop reads any board key prefix and raises a non-lock error
- the locked row's code span closes on its own backticks
- a lock conflict stops as locked, naming its holder
- an unpinned profile whose subscriptions all rest says until when
- a credential skip with a resting profile left waits as quota
- keep the output of a run skipped on a gateway credential error
- only error events and stderr count as a gateway credential error
- drop the jobs/cli check the rglob equality already covers (F-99)
- comment counting skips Markdown and non-comment # lines, names net shortcut loss, shares the diff parser
- rename test_counts to counts so it is not taken for a test file
- hidden_tests docstring names class bodies (F-176)
- the else of an if __name__ != main guard is hidden (F-175)

### Other

- the image jobs list includes counts.py
- move the test counting from gate_job to test_counts

## 0.12.1 (2026-12-21)

### Fixes

- migrate reports removed, kept or absent; settings file adapter split
- load setup from the located plugin first

### Other

- setup feature
- drop stale omi_check names after module move
- architecture feature and check entry; drop omi_check
- shared package and layout feature

## 0.12.0 (2026-12-21)

### Features

- the gate refuses tests pytest cannot collect

### Fixes

- main guard requires == (F-171)
- tests under class-body blocks are collected
- make the fork-point hidden-test filter testable and walk match and except*
- only an if __name__ block hides a test from pytest

## 0.11.0 (2026-12-20)

### Features

- quality control gets the cited plans and a board snapshot
- fix --profile moves a fix round to another engineer
- status flags items left in a running stage

### Fixes

- quality Locks protocol drops the unused lock
- keep features_since as on develop (F-158 skipped)
- quality-control live lock retries, never strands its chore, and status resumes it
- status resume rules live in workspace/domain (F-152)
- quality control lists the unreleased tasks once (F-158)
- quality control holds live-<key> while the agent runs (F-153)
- move the agents bridge test to the wiring tests (F-161)
- quality control refuses to pass with no criteria
- moving a child between features syncs both; QC tests follow the real close flow
- retry the live lock so a status probe cannot leave a task unlocked
- type Ports.board Board | None, only setup passes None (F-100)
- test run's infra fallback when a worker raises (F-151)

### Other

- lock_live tests join MergeLockTest; zero-criteria refusal covers a parentless task
- cover fix --profile through run_task and the agents bridge
- quality-control tests close the feature after adding children

### Not verified

- OMI-394.5: Run the plan with the installed plugins (omi-board 0.13.0, omi-squad 0.10.0), never with this checkout. (Process constraint: main ran every hardening-2 task from the installed omi-squad 0.10.0 / omi-board 0.13.0 cache; the QC container cannot see the plugin cache. Accepted by the user 2026-12-20.)

## 0.10.0 (2026-12-20)

### Features

- test and doc files outside Files are added to the task
- findings outside the task's Files are recorded, not a stop
- init syncs a clean host; run --wave --plan
- skip the re-review of a patch that did not change
- a review with only nit findings merges and records them on the board
- gate loads the web page in a browser for web tasks
- gate stops for main when a new test file is run by no verify command

### Fixes

- skip the engineer round when the lock is refused
- lock before fix round, gate/fix held-path tests, restore stage assert (fix-2)
- lock before gate loop, clean import ready key (review-plan fixes)
- remove duplicated review comment (F-147)
- review-plan fixes for throughput
- preserve merge state during recovery
- constrain gate recovery to active items
- gate after a needs_decision stop goes on to review and merge
- a dead worker stays a stop when the board is down too
- a cleanup error never kills a run
- a failed manual gate goes to the engineer only for started work
- a failed manual gate goes back to the engineer
- a counted round cut off then hitting infra/quota gives its attempt back
- a counted round cut off twice gives its attempt back
- only an engineer run collects as cut_off; the collect CLI prints infra
- collect maps a cut-off run to a cut_off outcome, not error text
- an OpenCode step cut off by the output limit is named and resumed once
- check every Modify path exists; precise delete/move notes; split domain files
- recheck a task's Files on develop before its engineer starts
- plugin prefix is the first segment; dedupe files add; seed old boards with SQL
- rename the RunFiles protocol to Trees (F-106)
- empty-text filter applies only to recording, never to the stop checks
- drop empty-text findings before recording so board keys stay aligned
- cross-plan deps in next_tasks --plan; init sync reporting
- check hub existence behind the repos port, not in init
- keep reviewed_sha current on skip; do not stamp partly recorded nits
- run only browser files under the selected apps (F-138)
- a file-less nit stops at findings instead of crashing finding add
- match the board's quick format in FINDING; record only nits the board accepted
- OpenCode runs count reasoning tokens and record cost
- judge only runner/script chain parts, kind-None glob token, empty inspect recreates
- drop real-repo half of browser-step gate test (F-139)
- browser gate image on reuse, collected-token rules, PlansRepo.closed_tasks
- gate_job tests reports the branch's browser files
- repo-relative app paths for uncollected, glob-only added tests, shared test-name walk
- report the novel member of a duplicate pair, not a base test (F-118)

### Other

- leftovers of OMI-380
- remove duplicate gate recovery case
- files-check --task filter and board client argv
- sibling glob test checks a sibling folder, not a duplicate
- drop the stale reviewed_sha comment (F-137)

### Not verified

- OMI-367.1: Close the gaps that let this release cycle's bugs reach review: (Accepted by the user 2026-12-20: 367.1 is a plan constraint heading whose plan is not in the QC container (backlog OMI-387); 367.3 needs Docker in the QC container, and a fake-port pipeline run showed the uncollected stop reaching main. Every hardening-1 task passed gate and review.)
- OMI-367.3: A gate stop that needs main (workspace config) reaches main as a stop line, never as an engineer fix round. The scope stop (`OMI-n scope: ...`) is the pattern. (Accepted by the user 2026-12-20: 367.1 is a plan constraint heading whose plan is not in the QC container (backlog OMI-387); 367.3 needs Docker in the QC container, and a fake-port pipeline run showed the uncollected stop reaching main. Every hardening-1 task passed gate and review.)

## 0.9.0 (2026-12-16)

### Features

- gate refuses lost assertions and duplicate tests
- gate job counts assertions and finds duplicate tests
- engineer skips attached findings that need files outside Files
- gate refuses a net loss of tests
- gate job counts removed and added test definitions

### Fixes

- re-ensure failure skips the stall push; drop the no-op pkill
- drop the unchanged-branch refusal; stop the agent before the stall push
- gate refuses a branch unchanged since review
- a hung run is marked timed_out, so collect's let-through is harness-neutral
- the collect let-through needs no JSON result, not a failed one
- only an engineer timeout counts as finished; collect reads a hung engineer's report
- a stalled run pushes its commits; a run that finished but hung counts as finished
- report only duplicates not already in a base group (F-116)
- duplicate test check uses merge base and class scope
- refusal always starts with the gate-refused prefix
- report only new duplicate pairs, count multi-pattern asserts once
- outside path must share the ruling's line
- test review_plan missing plan file (F-105)
- drop unused sq from collect (F-103)
- drop unused sq from last_run (F-102)
- test-drop marker must start a line; module no longer named test_*
- treat ---/+++ inside a diff hunk as content, not headers

### Other

- e2e fix rounds commit before the gate
- new duplicate reported over pre-existing base pair
- use cases share helpers by public names

## 0.8.0 (2026-12-15)

### Features

- the plan check refuses files created outside the layout; squad init runs it
- cancelled status, refused while an open task depends on the item
- edit --file sets an item's Files; quality control uses it
- quality control before release blocks the release until accepted
- a change outside Files stops for main instead of costing an attempt
- stop an agent run that hangs; engineers run tests in the foreground
- retry a task stopped at max_attempts; refused rounds are not counted
- build acceptance criteria from specs and plans
- quality control image variant, template and role skills

### Fixes

- restore FakeFiles append/move for pipeline Runs port
- delete shadowed RealFiles.exists (F-104)
- minimal agents Files port, PurePath-safe adapters, plan_check tested at its adapter
- port-typed open, pathlib base import and squad stopgap
- squad path-I/O guard uses the checker's ports-typed receiver rule (F-107)
- setup test builds workspace ports without a board, as the CLI does (F-101)
- drop the unused Squad import in the packet test (F-92)
- setup runs without omi-board
- README gives the plugin lookup order the code uses (F-85)
- release_ports builds PluginFiles once (F-98)
- keep _conflicting_merge_one in test_merge's Merge class (F-95)
- import release inside the wiring's full_suite to break the import cycle
- drop unused REAL_EXEC/REAL_RUN and docker imports in e2e agents tests (F-92)
- one needed_picks, drop fake board scripting, hoist test imports
- pure plan checks, sync use case, DockerContainers daemon
- stop triple-collecting Runs in e2e agents tests (fix-4)
- reviewability of agents feature (fix-3)
- agents domain tests insert scripts path before importing omi_squad
- restore cleanup race test, build jobs once, drop dead imports (fix-1)
- one docker containers query and public names across docker modules (fix-1)
- hub rev-parse and status probes do not raise (fix-1)
- opencode duration from event timestamps (F-59)
- move repo_of test to settings_file, correct cycle comment
- quality control must not create a hub
- quality control checks the host's develop
- a checkout's squad uses its sibling omi-board and omi-skills
- check playwright pin by regex, not exact version (F-75)
- drop redundant /ms-playwright assert (F-74)
- a stalled run keeps its last output
- probe owner lock before merge_one; rename lock helpers to _os_lock
- owner lock replaces merge_pid for requeued-merge parking
- park a requeued merge only when its owner run is gone
- gate JSON test produces a stop and asserts its keys (F-77)
- init skips step findings, a failed requeued merge parks, cancelled bugs are closed
- report a refused per-merge sync once; gate JSON stops carry no sync field
- sync the host's develop after every merge
- merge reports every key it merges
- let the drain decide which merge stops a run reports
- report drained merges once, by the run that owns them
- a run merges items queued while it ran
- plan check skips closed tasks; entry scripts are not packages
- plan check joins repo paths, parses like omi-board, drops workspace scan
- review fixes for cancelled status (hub levels, active-stage cancel, containerDone, milestones)
- the browser layer installs playwright for the agent user
- gate reviews an item whose re-review died
- doc approve does not refuse a plan for tasks already done
- a re-review in progress keeps its container when another run ends
- record merge before-sha on the hub; disclose unclaimed rows in every unit
- quality control round-trip, whole-range merge, unclaimed disclosure
- quality control per plugin tag, text-checked carry-over, kept reports
- exit 2 only for edit --file type errors
- remove the group when the run raises, then re-raise
- a rebuild keeps the browser image and its container
- rewrite the report before removing the group (F-70)
- the quality control agent runs on the browser image
- remove quality chore group so finish keeps its report
- quality chore always ends done, never back to ready
- drop quality files fallback; compute not-verified once (nits)
- reuse open quality bug instead of duplicating it
- only quality-control accept sets accepted
- unknown quality result is CANNOT_CHECK and blocks the gate
- unreported criterion is CANNOT_CHECK, not passed
- quality run drops stale report, collects outcome, holds review stage
- gate accepts the report for the requested sha, not the newest mtime
- drop dead effort fallbacks in the resume wrappers (F-67)
- keep the retry line in summary.md; approve plan edits with --repo
- refund a fix round whose move_stage raises InfraError (F-66)
- send the profile's effort on every OpenCode run and Claude Code resume
- refund a fix round that raises InfraError; collect treats no_report as blocked
- release a killed drainer's gate slot through slots.release_held (F-65)
- ask an engineer once for a missing report before stopping for main
- free a killed drainer's gate slot when requeueing its merge
- race the cleanup test after iterdir lists its paths (F-63)
- an interrupted merge never blocks the merge queue
- race-tolerant cleanup with one shared failure note
- a task closed by hand leaves no containers or volumes behind
- keep a change outside Files from taking cli.py with it
- a hung run stops as stalled, not infra
- next skips tasks that are already done
- run refuses a max_attempts task only at the limit
- a retry round that errors still leaves its trace
- honour --retry only at a max_attempts stop
- qualify features by their task merge sha

### Other

- fake ports put scripts/ on sys.path
- the gate appends its summary through the runs port
- pipeline and quality use cases do file I/O through ports
- agents and shared domain do file I/O through ports
- name the skill document test after its folder
- entry CLI per command group and container jobs; whole plugin guarded
- workspace feature behind ports
- release feature behind ports
- quality domain and use cases do no file I/O
- quality feature behind ports
- drive fix_round and run_task directly in their mirrored tests
- pipeline run use cases, run scenarios as e2e tests
- pipeline merge use case and merge lock adapter
- drive the gate use case directly in test_gate
- load the run state once in the gate command
- name the pipeline repo_of port Repos, as plan.ports does
- pipeline domain, gate and review use cases
- leftovers of OMI-306
- plan feature (init, next, sync) behind ports
- agents feature behind ports
- shared paths, run state and container jobs
- split docker into naming, stacks and docker adapters
- board client, git and harness under shared/adapters
- shared domain and settings file, architecture guard
- SOLID and Clean Architecture in conventions, skills and the reviewer
- engineers iterate on test ids and run the step's files once
- empty quality report for sha passes the release gate
- leftovers of OMI-251
- Revert "test(squad): a risk finding never rides along with a task"
- a risk finding never rides along with a task
- gate returns a plain 3-tuple as the plan says
- next skips a task closed as done, whatever its stage
- Revert "chore: leftovers of OMI-244"
- leftovers of OMI-244
- Revert "test(squad): approve hub fixture plans against an empty repo"
- approve hub fixture plans against an empty repo
- share task merge lookup in features_since
- drop duplicate pip, refresh two comments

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

