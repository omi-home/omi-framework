from omi_skills.database.domain.object_rules import ENTRY_ORDER, order_entry
from omi_skills.shared.ports import FileSource


def entry_lines(cfg, app, files: FileSource) -> list[str]:
    """Lines for the Postgres `schema.sql`, in an order pgschema can load (checked with 1.15):
    types, sequences; functions and procedures (a table's trigger needs its function first);
    tables in foreign-key order; functions and procedures whose signature names a table
    (`RETURNS SETOF orders` needs the table first); views, each after the views it reads;
    then `security/`. Never `scripts/`.

    shortcut: objects are matched by name across schemas; qualify if two schemas share a name.
    """
    rels = sorted(files.files(cfg, app, (".sql",)))
    texts = {}
    for rel in rels:
        parts = rel.split("/")
        if len(parts) == 3 and parts[1] in ENTRY_ORDER:
            texts[rel] = files.read(cfg.root / app.project_path(rel))
        elif parts[0] == "security":
            texts[rel] = ""
    return order_entry(texts)
