## 0.25.0 (2027-01-02)

### Features

- a style check for web apps with a tokens file
- ESLint rules for a TypeScript API
- detect and scaffold a TypeScript API

### Fixes

- keep a backend beside a tools package.json
- a root of tools is no app, tests are free in the ESLint rules
- name typescript@6 in the style check's install lines
- no lost fix round after a usage limit, public/ free in plans
- refuse only the entry folder in TypeScript ESLint rules
- refuse relative ports and entry imports in TypeScript ESLint rules
- keep next and react stacks with workspace files

### Other

- assert no below-scan without a package.json
- scan below only folders with a package.json
- tokens file and the TypeScript backend

## 0.24.0 (2027-01-01)

### Features

- name the file of a repeated risk
- check the acceptance criteria in a plan review

### Fixes

- read a fixed finding as closed and clear the open nits
- start the test workers on Windows

## 0.23.1 (2027-01-01)

### Other

- how to split a task or a bug

## 0.23.0 (2027-01-01)

### Features

- next offers a task that only runs a locked test

## 0.22.1 (2026-12-31)

### Other

- a plan is reviewed before its approval
- how feedback is read and closed

## 0.22.0 (2026-12-31)

### Features

- the plan skill limits the size of a task
- init shows what the plan check could not check

### Fixes

- accept a Go package in the folder above its migrations
- accept a test beside a web app's entry file
- a Go app may declare layers beside internal

### Other

- the skills say what the checks do
- the architecture check names each stack's layout

## 0.21.0 (2026-12-30)

### Features

- the gate runs the tests of the task's files

### Fixes

- handle renames, non-ASCII paths and wildcard tests folders

## 0.20.1 (2026-12-30)

### Fixes

- a plan names the criteria it covers
- read the forward step and more Mermaid forms for the erDiagram check
- name tests behind a build tag instead of calling code untested

## 0.20.0 (2026-12-27)

### Features

- the review request names what omi-lint already checked
- lint commands and coverage files in the settings

### Fixes

- refuse coverage in the top-level verify

### Other

- the lint CLI test expects the command in lint
- the Go guide names lint for golangci-lint

### Not verified

- OMI-619.2: Everything works on Linux, macOS and Windows; stdlib only. (No macOS machine here; Linux checked, Windows checked in part under Wine. Accepted by the user on 2026-12-27.)

## 0.19.0 (2026-12-25)

### Features

- one command for the rules
- the rules of omi-check in their own plugin

### Fixes

- bare commands run their help default directly
- find omi-lint from a subfolder
- bare command prints the full help
- bare command exits 2 and forwards check argv
- address review round 1 (F-220 revert follow-up, USERPROFILE, hook prefix, templates, paths)

## 0.18.1 (2026-12-25)

### Fixes

- check a created path that contains a space
- check a created path that contains a space
- check a created path that contains a space

### Other

- stop a hung test by name after its own limit
- ask for acceptance criteria the workspace can check

## 0.18.0 (2026-12-24)

### Features

- conventions and skills follow the declared layers
- a Go app declares its own layers

### Fixes

- tidy the layout refusals from the end-of-plan review (fix-1)
- no import and no table gets around the declared layers
- refuse broken layers tables and review nits
- drop redundant ./ strip in layer folder normalisation (F-239)
- layer folders drop empty and dot parts
- declared-only plan check skips plugin paths
- a contradiction with the project constraints always reaches the user
- Go import rules with a go.mod above the app
- files-check finds tests that read a non-code file

### Other

- tighten layer table and go_layers helpers
- one import loop in check_go
- by-layer refusals at both go.mod depths
- tighten the go.mod search and lint template checks
- how to keep a plan and the project constraints in agreement

### Not verified

- OMI-545.1: With the two tables above in a copy of minibox's settings, omi-check reports no `flat` and no `layers` violation for `identity` and `bff/admin`. (Accepted by the user: the agent cannot reach the real project. Checked by hand on a copy of its backend: 0 flat and 0 layers findings, and a planted forbidden import was reported. One of the two layer tables was written from the existing imports, because the spec does not give it.)

## 0.17.0 (2026-12-23)

### Features

- an empty project can opt in
- engineers prove that tests fail without the code

### Fixes

- quality control follows the role's marked stand-in
- detect --write prints the saved skills section
- keep a hand-set verify when apps are filled in
- migrate refuses a skills section with no apps

### Not verified

- OMI-517.6: With `quality_control_docker` on, `docker version` inside the quality control container shows the host's server, and a container started from there with a mount from the scratch folder sees its files. (checked by hand on real Docker Desktop (server 29.8.1, Windows) at 8e4b2ac, without a full quality control run by an agent)
- OMI-517.9: After a quality control run with Docker on, no container, volume or scratch folder of its throwaway workspaces is left, and a container that existed before is still there. (checked by hand on real Docker Desktop (server 29.8.1, Windows) at 8e4b2ac, without a full quality control run by an agent)

## 0.16.0 (2026-12-23)

### Features

- a column comment can declare it is not a foreign key
- check_plan reports a layer module without its mirrored test

### Fixes

- read wrapped and escaped Alembic column comments
- a comment mark inside a column comment keeps the declaration
- check_plan accepts the test of a module in a python subfolder app
- check_plan's missing-test fix names a repo-relative path

### Other

- make two board and skills tests pass on Windows
- cover the not-a-foreign-key comment on added columns
- a direct run of test_go_layout runs GoExpectedTestTest
- go_expected_test does not exempt main.go
- check_plan asks for the test of a platform module

## 0.15.0 (2026-12-22)

### Features

- one emoji-free quick review format with file, comma places and Verdict (OMI-472)
- omi-check I/O fix text names the port type (OMI-473)
- a plan without a spec carries Acceptance criteria (OMI-458)

### Fixes

- quick review format test asserts the last-line Verdict rule and comma form (F-217)

## 0.14.0 (2026-12-22)

### Features

- setup writes golangci-lint and eslint configs
- setup turns the architecture rules on for a new project
- the plan check knows Go, React and Next.js layouts
- omi-check enforces the Clean layout in React and Next.js apps
- Clean layout rules for React and Next.js
- omi-check enforces the Clean layout in Go apps
- Clean layout rules for Go

### Fixes

- lint says what to add to an own golangci config
- the Go import reader stops at the head of the file
- GoImports reads the head of a file as tokens
- eslint entry lists match web_place
- proxy.ts and proxy.js are an entry of a Next.js app
- a one-line import group ends on its line
- AppFiles.present, so omi-check does not read the port call as file I/O in a use case
- depguard entries are exact or path forms so netshop is not net (F-6)
- an eslintrc config counts as the app's own in setup lint (F-3)
- eslint library rules match anchored regexes, not path segments (F-2)
- setup lint refuses a project with architecture off (F-1)
- python layout test checks every IMPORTS key is a guide file (F-212)
- config.md lists Features/<Feature> for a lone dotnet app (F-214)
- feature detection sees a lone dotnet app's Features and skips cache folders (F-1..F-3)
- a .py plan path never goes to a go, react or nextjs app
- a Python file in a Go or web repo is still checked as a plugin path
- plan check names repo-relative sources, configured app beats a synthetic one (F-1..F-3)
- WebImports reads specifiers once, so aliased and relative imports on one line both resolve
- catch-all tsconfig path and relative imports no longer mangled by an alias
- components/ui is exempt from the fetch rule, shared-to-feature case runs (F-1, F-3)
- Go library rule runs without go.mod
- platform importing cmd is told to move code into platform (F-2)
- a feature's e2e folder is not flat (F-1)
- Go fix texts per refused import, platform/domain keeps out of features (F-1, F-2, F-4)
- any Go file outside the layer folders is flat (F-3)
- python apps get the entry folder and the layered guide

### Other

- Go and React guides teach the Clean layout
- file access of setup lint goes through its own AppFiles port (F-4)
- drop the config check web_place never needed (F-2)
- python layout test reads one token per line and checks the guide's imports

### Not verified

- OMI-460.3: `golangci-lint version` works in the squad's Go image. (no Docker in the check environment; checked by hand: the Go layer built on the squad base image runs golangci-lint 2.16.0 as the agent user)

## 0.13.1 (2026-12-22)

### Fixes

- drop test_code_suffixes (F-202)
- FakeFileSource.files keeps its docstring (F-201)
- source files named like a test get a mirror finding; flat only for code suffixes (OMI-438, OMI-441, F-181, F-193)
- tests/layout reuses the shared FakeFileSource and asserts the database app is never walked (F-182, F-183)
- a flat feature module under features/ names its feature without .py (F-76)

### Other

- fake rmdir computes held once (F-190)
- claude_settings docstring drops the migrated files (F-189)

## 0.13.0 (2026-12-22)

### Features

- framework-feedback skill, always-on line and setup command

### Fixes

- field feedback keeps run paths and redacts an unlabelled project's name
- framework-feedback passes --redact only for a non-empty list and names this project for --project

## 0.12.0 (2026-12-21)

### Features

- the gate refuses lost comments and shortcut markers

### Fixes

- package folders by path; another package's fix hint

## 0.11.0 (2026-12-21)

### Features

- flag code in top-level scripts

### Fixes

- state files adapter split, wrapper rule for plugins only, comments restored
- file source docstring says app-relative paths (F-179)
- migrate reports removed, kept or absent; settings file adapter split
- another package's domain and ports stay allowed (F-1)
- another package's import is external in every app scope
- cover top-level wrappers in the architecture guard (F-187)
- reword the test_ui_design shortcut comment (F-186)
- drop dead mirror exclusions (F-184)
- drop unused setup adapter helpers
- restore nextjs-only scaffold target
- name app-relative walks rels (F-180)
- collect use-case attribute names once (F-114)
- detect generic Protocol bases (F-113)
- keep object file discovery out of domain
- address OMI-419 review findings
- address database review findings
- remove duplicate dbproject imports (F-177)
- return app-relative file paths (F-91)
- simplify plan path splitting (F-90)
- cache plan package names (F-89)

### Other

- whole plugins pass the architecture rules
- debt feature
- setup feature
- drop stale omi_check names after module move
- architecture feature and check entry; drop omi_check
- database project rules and db tools
- database feature, migration rules
- shared package and layout feature
- leftovers of OMI-417

## 0.10.1 (2026-12-21)

### Other

- plan edits the spec instead of reinterpreting it

## 0.10.0 (2026-12-16)

### Features

- gate refuses lost assertions and duplicate tests
- architecture rules for private use-case imports and unused port methods
- gate refuses a net loss of tests

### Fixes

- emit bare pathlib on star import (F-108)
- test-drop marker must start a line; module no longer named test_*

### Other

- web settings and quota modules, whole plugin guarded

## 0.9.0 (2026-12-15)

### Features

- layers rule catches file I/O through paths in domain and use cases
- the plan check refuses files created outside the layout; squad init runs it
- layers, flat, mirror and sections rules behind skills.architecture
- read Python and JavaScript imports for the architecture check
- architecture domain: places, dependency rule, mirrors, dividers
- warn when a plan step runs whole pytest files serially
- a plan task's Level below its Risk needs a reason
- warn when a plan step runs a whole test folder
- quality-control skill; designs require acceptance criteria

### Fixes

- architecture rules handle entry scripts, flat files and ports imports
- port-typed open, pathlib base import and squad stopgap
- check_tree/check_plan take FileSource and import readers as parameters (F-78)
- remove section dividers from check_tree (F-79)
- record scripts dirs by project path; one app loop in check_plan
- walk once per app by (path, stack); created scripts folder is a package
- architecture rules handle several packages, script folders and JS api
- plan check skips closed tasks; entry scripts are not packages
- plan check joins repo paths, parses like omi-board, drops workspace scan
- check_tree finds packages under <plugin>/scripts/<pkg> (F-1)
- JS import line anchored at the specifier line
- Python imports catch NUL bytes, name from-import members, __init__ relative base
- JS I/O subpaths and dead branches in architecture domain
- architecture domain review fixes: layer packages, shared ban, JS mirrors

### Other

- the architecture checker follows its own layout rules
- SOLID and Clean Architecture in conventions, skills and the reviewer
- nested test folders with importlib mode

## 0.8.0 (2026-12-10)

### Features

- init refuses a plan whose Files miss a test

## 0.7.1 (2026-12-10)

### Other

- risk medium in plan and squad skills; web medium badge

## 0.7.0 (2026-12-09)

### Features

- setup proposes parallel verify (pytest-xdist); execute requires independent tests
- verify entries may name the paths they cover

## 0.6.0 (2026-12-08)

### Features

- plans give every task a level

