from omi_skills.database.domain.object_rules import ENTRY_ORDER, order_entry
from omi_skills.shared.ports import FileSource


def _object_rels(files: FileSource, cfg, app) -> list[str]:
    rels = sorted(files.files(cfg, app, (".sql",)))
    return [rel for rel in rels if (len(rel.split("/")) == 3 and rel.split("/")[1] in ENTRY_ORDER)
            or rel.split("/")[0] == "security"]


def entry_lines(cfg, app, files: FileSource) -> list[str]:
    texts = {
        rel: files.read(cfg.root / app.project_path(rel))
        for rel in _object_rels(files, cfg, app)
    }
    return order_entry(texts)
