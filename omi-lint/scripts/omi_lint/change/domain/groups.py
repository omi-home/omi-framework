"""The rule groups of a change check, and which of them ran clean (pure)."""

GROUPS = {
    "architecture": "layers, file places, mirrored tests, section dividers",
    "layout": "file and folder names",
    "database": "keys, timestamps, foreign keys, schema docs",
    "scope": "files outside the task's Files",
    "losses": "lost tests, assertions, comments and shortcut markers",
    "tests": "duplicate, hidden and uncollected tests",
    "proof": "each Proof line names a changed file and a real test; not whether every branch has one",
    "linters": "the project's own linter commands",
}

_RULES = {
    "architecture": ("layers", "flat", "mirror", "sections", "ports"),
    "layout": ("layout", "naming"),
    "database": ("db-entry", "db-name", "db-fk", "db-table", "db-docs"),
    "scope": ("scope",),
    "losses": ("lost-tests", "lost-asserts", "lost-comments", "lost-shortcuts"),
    "tests": ("duplicate-test", "hidden-test", "uncollected-test"),
    "proof": ("proof",),
    "linters": ("linters",),
}


def group_of(rule: str) -> str:
    return next(group for group, rules in _RULES.items() if rule in rules)


def clean_groups(ran: set[str], violated: set[str]) -> list[dict]:
    """`{"group", "checks"}` for each group that ran without a violation, in the order of `GROUPS`."""
    return [{"group": group, "checks": checks} for group, checks in GROUPS.items()
            if group in ran and group not in violated]
