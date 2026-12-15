"""omi-skills' omi_setup module and main's role file and settings in workspace `sq`."""
import importlib.util
import json
import sys

from ...shared.adapters.settings_file import PLUGIN_DIR, locate_plugin
from ...shared.domain.squad import Squad


class OmiSetup:
    def __init__(self, sq: Squad):
        self.sq = sq

    def _module(self):
        """The module imported from the located plugin (its scripts folder on sys.path)."""
        scripts = locate_plugin("omi-skills", self.sq.root, "OMI_SKILLS_DIR") / "scripts"
        if str(scripts) not in sys.path:
            sys.path.insert(0, str(scripts))
        spec = importlib.util.spec_from_file_location("omi_setup", scripts / "omi_setup.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    def ensure_role_file(self) -> bool:
        agents = self.sq.root / ".claude" / "AGENTS.md"
        if agents.exists():
            return False
        agents.parent.mkdir(parents=True, exist_ok=True)
        agents.write_text((PLUGIN_DIR / "templates" / "main" / "AGENTS.md").read_text(encoding="utf-8"),
                          encoding="utf-8", newline="\n")
        return True

    def denied(self) -> list[str]:
        settings = self.sq.root / ".claude" / "settings.json"
        return json.loads(settings.read_text(encoding="utf-8")).get("permissions", {}).get("deny", []) \
            if settings.exists() else []

    def apply_isolation(self, skills: list[str]) -> None:
        self._module().apply_isolation(self.sq.root, skills)
