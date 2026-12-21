from omi_skills.database.domain.object_rules import ENTRY, OUTSIDE, name_ok, object_violations
from omi_skills.database.domain.table_rules import DB
from omi_skills.database.use_cases.entry_lines import entry_lines, object_files
from omi_skills.shared.domain.stacks import DB_FOLDERS, DB_FREE_FOLDERS, STACKS
from omi_skills.shared.domain.violation import Violation
from omi_skills.shared.ports import FileSource


def _entry_rule(cfg, app, files: FileSource) -> list[Violation]:
    path = app.project_path(ENTRY)
    entry = cfg.root / path
    if not files.exists(entry):
        return [Violation("db-entry", path, None, "schema.sql is missing", "run omi_db_entry.py")]

    def includes(lines):
        return [line.strip() for line in lines if line.strip().startswith("\\i ")]

    current = includes(files.read(entry).splitlines())
    expected = includes(entry_lines(cfg, app, files))
    if current != expected:
        return [Violation("db-entry", path, None, "schema.sql does not list the object files in load order",
                          "run omi_db_entry.py")]
    return []


def check_dbproject(cfg, files: FileSource) -> list[Violation]:
    out: list[Violation] = []
    for app in cfg.apps:
        if app.stack != "database":
            continue
        bad_schemas = set()
        rels = object_files(files, cfg, app)
        for rel in rels:
            parts = rel.split("/")
            if parts[0] in DB_FREE_FOLDERS or rel == ENTRY:
                continue
            if len(parts) != 3 or parts[1] not in DB_FOLDERS:
                out.append(Violation("layout", app.project_path(rel), None, OUTSIDE, STACKS["database"].fix))
                continue
            if not name_ok(parts[0], app.database) and parts[0] not in bad_schemas:
                bad_schemas.add(parts[0])
                out.append(Violation("naming", app.project_path(parts[0]), None,
                                     f"schema folder '{parts[0]}' is not {DB[app.database]['case']}",
                                     f"rename to {DB[app.database]['fix'](parts[0])}"))
            text = files.read(cfg.root / app.project_path(rel))
            out.extend(object_violations(app, rel, text))
        out.extend(_entry_rule(cfg, app, files))
    return out
