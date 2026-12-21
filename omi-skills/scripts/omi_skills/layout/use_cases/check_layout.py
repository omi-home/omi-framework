"""Run the layout and naming rules through a FileSource port."""
from ...shared.domain.stacks import STACKS
from ...shared.domain.violation import Violation
from ...shared.ports import FileSource
from ..domain.file_rules import in_migrations, path_violations


def check_layout(cfg, files: FileSource) -> list[Violation]:
    out: list[Violation] = []
    seen_dirs: set[str] = set()
    for app in cfg.apps:
        rules = STACKS[app.stack]
        if rules.db_project:
            continue
        for project_rel in files.files(cfg, app, rules.exts):
            prefix = "" if app.path == "." else app.path + "/"
            rel = project_rel[len(prefix):] if prefix and project_rel.startswith(prefix) else project_rel
            if in_migrations(rel, app.migrations):
                continue
            out.extend(path_violations(app, rules, rel, seen_dirs))
    return out
