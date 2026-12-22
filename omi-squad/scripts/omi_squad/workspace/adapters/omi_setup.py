"""omi-skills' setup use case and main's role file and settings in workspace `sq`."""
import json
import sys
from pathlib import Path

from ...shared.adapters.settings_file import PLUGIN_DIR, locate_plugin
from ...shared.domain.errors import ConfigError
from ...shared.domain.squad import Squad


class OmiSetup:
    def __init__(self, sq: Squad):
        self.sq = sq

    def _module(self):
        """The apply_isolation use case and settings adapter from the located plugin."""
        scripts = locate_plugin("omi-skills", self.sq.root, "OMI_SKILLS_DIR") / "scripts"
        if str(scripts) in sys.path:
            sys.path.remove(str(scripts))
        sys.path.insert(0, str(scripts))
        for name in tuple(sys.modules):
            if name == "omi_skills" or name.startswith("omi_skills."):
                module = sys.modules[name]
                file = Path(module.__file__).resolve() if getattr(module, "__file__", None) else None
                if file is None or not file.is_relative_to(scripts.resolve()):
                    del sys.modules[name]
        try:
            from omi_skills.setup.adapters.claude_settings import ClaudeSettings
            from omi_skills.setup.use_cases import apply_isolation
        except (ImportError, AttributeError) as e:
            raise ConfigError(f"omi-squad needs omi-skills with the omi_skills package (0.11.0 or later); "
                              f"found {scripts} ({e})") from e
        return apply_isolation, ClaudeSettings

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
        use_case, settings = self._module()
        use_case.apply_isolation(self.sq.root, skills, settings())
