from pathlib import Path

from ..domain.sections import _EPIC_TEMPLATE


class TemplateFiles:
    def read(self, kind):
        if kind == "epic":
            return _EPIC_TEMPLATE
        base = Path(__file__).resolve().parents[2]
        return (base / "templates" / f"{kind}.md").read_text(encoding="utf-8")
