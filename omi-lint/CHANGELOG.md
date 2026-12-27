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

