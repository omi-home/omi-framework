"""Real filesystem copying for packet building (behind the agents Files port)."""
import shutil
from pathlib import Path


class RealFiles:
    def copy_context(self, root, items, context):
        from ..domain.packet_text import _design_feature, _links, design_paths
        context = Path(context)
        if context.exists():
            shutil.rmtree(context)
        copied = []
        for kind in ("spec", "plan"):
            for target in dict.fromkeys(t for item in items for t in _links(item, kind)):
                source = Path(root) / target
                if source.is_file():
                    dest = context / kind / source.name
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(source, dest)
                    copied.append(dest)
        designs = dict.fromkeys(_design_feature(p) for item in items for p in design_paths(item))
        for feature in designs:
            dest = context / "design" / feature.name
            shutil.copytree(Path(root) / feature, dest, ignore=shutil.ignore_patterns("approved"))
            copied += sorted(p for p in dest.rglob("*") if p.is_file())
        system = Path(root) / "docs" / "design" / "design-system.md"
        if designs and system.exists():
            shutil.copy2(system, context / "design" / "design-system.md")
            copied.append(context / "design" / "design-system.md")
        return copied
