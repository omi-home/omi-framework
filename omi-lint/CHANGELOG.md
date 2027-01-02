## 0.7.0 (2027-01-02)

### Features

- layer rules of a TypeScript API
- layout and names of a TypeScript API

### Fixes

- a blanked bracket is still a call
- a fetch call is never hidden or doubled
- a method named fetch is no call of fetch
- no lost fix round after a usage limit, public/ free in plans
- a usage limit at the review never costs a second engineer run
- leave the public folder of a web app alone

### Other

- wrap a long line

## 0.6.0 (2027-01-01)

### Features

- name new branches without a proof

### Fixes

- refuse a proof path that is only the repo folder
- walk the AST iteratively in the branch check
- start the test workers on Windows

## 0.5.0 (2027-01-01)

### Features

- read sub-tasks in a plan

## 0.4.3 (2026-12-31)

### Fixes

- the plan check takes --repo . and an internal test
- accept a Go package in the folder above its migrations
- accept a test beside a web app's entry file
- the plan check gives the verdict of the check
- the plan check gives the verdict of the check
- accept internal and build-tagged Go tests
- a Go app may declare layers beside internal
- the plan check skips paths the settings ignore

## 0.4.2 (2026-12-30)

### Fixes

- name the build tag of a test the change does not touch
- read the T-SQL spellings of sp_rename
- a rename across files demands the table of the file that renames
- the docs check follows rollbacks, dropped and renamed tables

### Other

- read the string spans of tables_left with one regex
- mark the CREATE TABLE AS SELECT limit of tables_left

## 0.4.1 (2026-12-30)

### Fixes

- match two characters per relationship end and cut a rollback at the next def
- read the forward step and more Mermaid forms for the erDiagram check
- name tests behind a build tag instead of calling code untested
- a new table must be in the erDiagram
- an excused file's lost comments leave the change-wide total
- a folder or gitlink is not a file a proof can name
- a proof path outside the repo is refused, not a git error
- a Ruling line and a proof of unchanged code count as the packet says

### Other

- docs edits in the e2e checks hold the erDiagram
- read the change's paths once per check (F-283)

## 0.4.0 (2026-12-27)

### Features

- name the added lines no test runs
- the project's linters run on the apps a change touches
- lint commands and coverage files in the settings
- a Proof line must name a changed file and a real test

### Fixes

- a real proof is not refused, and architecture is clean only where it ran
- an allowed proof rule is neither clean nor off
- untested reads each go.mod once and takes a Windows app path
- rewrap the README lines about the clean groups (F-282)
- join the short README line about the plain check's JSON (F-281)
- refuse coverage in the top-level verify
- drop the unused bare repo from the has_test error test (F-280)
- tighten the proof rule per review round 1

### Other

- a linter command gets no input
- where the plan check differs from the import

### Not verified

- OMI-619.2: Everything works on Linux, macOS and Windows; stdlib only. (No macOS machine here; Linux checked, Windows checked in part under Wine. Accepted by the user on 2026-12-27.)

## 0.3.0 (2026-12-26)

### Features

- check --task judges a change against its task
- the rules on a change

### Fixes

- a non-UTF-8 lint.json exits 2 with one line (F-2)
- a failed git show is a ConfigError, not empty text (F-3)
- change violations in rule order (F-1)
- an escaped quote no longer ends a string (F-255)

### Other

- the non-UTF-8 task test uses run_main (F-3)
- a gitlink reaches git show, nothing passes as empty (F-1)
- pin the excused total, the pair count and the object check

### Not verified

- OMI-602.2: Everything works on Linux, macOS and Windows; stdlib only. (Accepted by the user 2026-12-27: no macOS machine to check on. Linux passed; Windows passed with Windows Python under Wine; standard library only.)

## 0.2.1 (2026-12-26)

### Fixes

- the plan check reads Create lines after other bullets

## 0.2.0 (2026-12-25)

### Features

- one command for the rules
- the rules of omi-check in their own plugin

### Fixes

- bare commands run their help default directly
- bare help via set_defaults, no private argparse fields (F-254)
- bare command prints the full help
- bare command exits 2 and forwards check argv
- address review round 1 (F-220 revert follow-up, USERPROFILE, hook prefix, templates, paths)
- restore moved sqlparse after F-220 revert (F-220)
- share the seen-check in check_go (F-238)
- respect backslash escapes in Alembic/EF strings (F-220)

### Other

- Revert "fix: respect backslash escapes in Alembic/EF strings (F-220)"

