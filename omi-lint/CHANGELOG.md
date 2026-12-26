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

