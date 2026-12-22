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

