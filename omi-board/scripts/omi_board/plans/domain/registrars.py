"""Pure scan: of a repo's Python sources, those that register a module's commands."""
import re

from .importers import importers


def registrars(module_path: str, sources: dict[str, str]) -> list[str]:
    """Sorted source files importing `module_path` whose text calls `<stem>.register(` or `<stem>.register_<word>(`."""
    stem = module_path.rsplit("/", 1)[-1][:-3]
    pattern = re.compile(rf"(?<![\w.]){re.escape(stem)}\.register(?:_\w+)?\(")
    return [path for path in importers(module_path, sources) if pattern.search(sources[path])]
