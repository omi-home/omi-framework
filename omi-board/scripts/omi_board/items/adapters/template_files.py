from pathlib import Path

from ..domain.catalog import KINDS, check_value
from ..domain.sections import _EPIC_TEMPLATE


class TemplateFiles:
    def __init__(self, root=None):
        self.root = root

    def read(self, kind):
        check_value("kind", kind, KINDS)
        if kind == "epic":
            return _EPIC_TEMPLATE
        base = Path(__file__).resolve().parents[2]
        return (base / "templates" / f"{kind}.md").read_text(encoding="utf-8")
