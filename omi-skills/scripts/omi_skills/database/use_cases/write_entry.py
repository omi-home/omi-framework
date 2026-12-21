from omi_skills.database.domain.entry_file import entry_text
from omi_skills.database.domain.object_rules import ENTRY
from omi_skills.database.ports import EntryFile
from omi_skills.database.use_cases.entry_lines import entry_lines
from omi_skills.shared.ports import FileSource


def write_entry(cfg, app, files: FileSource, entry: EntryFile, check: bool) -> tuple[int, str]:
    target = cfg.root / app.project_path(ENTRY)
    text = entry_text(entry_lines(cfg, app, files))
    current = entry.read(target)
    rel = app.project_path(ENTRY)
    if check:
        if current != text:
            return 1, f"omi_db_entry: {rel} is out of date; run omi_db_entry.py"
        return 0, f"omi_db_entry: {rel} is up to date"
    if current == text:
        return 0, f"omi_db_entry: {rel} unchanged"
    entry.write(target, text)
    return 0, f"omi_db_entry: wrote {rel}"
