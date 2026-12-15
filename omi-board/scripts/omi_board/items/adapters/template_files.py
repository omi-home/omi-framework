from pathlib import Path

class TemplateFiles:
    def __init__(self, root=None): self.root = root
    def read(self, kind):
        if kind == "epic":
            from ..domain.sections import template_text
            return template_text(kind)
        base = Path(__file__).resolve().parents[2]
        return (base / "templates" / f"{kind}.md").read_text(encoding="utf-8")
