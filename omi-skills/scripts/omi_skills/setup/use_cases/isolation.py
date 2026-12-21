"""isolation: skills from other sources visible in a project, through Claude's settings port."""
from ..domain.skill_jobs import OMI_PLUGIN, _dict, _list
from ..ports import ClaudeSettings


def isolation(root, home, claude: ClaudeSettings) -> dict:
    """Return {"plugins": [...], "skills": [...], "synced": bool, "notes": [...]}."""
    claude_dir = home / ".claude"
    enabled: dict[str, bool] = {}
    for f in (claude_dir / "settings.json", root / ".claude" / "settings.json", root / ".claude" / "settings.local.json"):
        enabled.update(_dict(claude.read_json(f).get("enabledPlugins")))
    installed = _dict(claude.read_json(claude_dir / "plugins" / "installed_plugins.json").get("plugins"))

    def entry(pid: str, source: str, folder) -> dict:
        skills = claude.skills_in(folder / "skills") if folder else []
        return {"id": pid, "source": source, "skills": [s["name"] for s in skills],
                "jobs": sorted({j for s in skills for j in s["jobs"]})}

    plugins, notes = [], []
    for pid, entries in sorted(installed.items()):
        if OMI_PLUGIN.match(pid) or enabled.get(pid) is not True:
            continue
        here = [e for e in _list(entries) if isinstance(e, dict) and isinstance(e.get("installPath"), str)
                and (e.get("scope") == "user" or claude.same_path(e.get("projectPath"), root))]
        if here:
            plugins.append(entry(pid, "plugin", claude.path(here[-1]["installPath"])))
    synced_dirs = claude.synced_dirs(claude_dir)
    for pid, on in sorted(enabled.items()):
        if pid.endswith("@synced") and on is True:
            folder = synced_dirs.get(pid.removesuffix("@synced"))
            plugins.append(entry(pid, "synced", folder))
            if folder is None:
                notes.append(f"{pid}: synced from claude.ai, not found on disk; check the session skill list")

    deny = set(_list(_dict(claude.read_json(root / ".claude" / "settings.json").get("permissions")).get("deny")))
    skills = []
    for source, folder in (("personal", claude_dir / "skills"), ("project", root / ".claude" / "skills")):
        for s in claude.skills_in(folder):
            if f"Skill({s['name']})" not in deny:
                skills.append({"name": s["name"], "source": source, "jobs": s["jobs"]})
    synced = bool(claude.read_json(claude_dir / "settings.json").get("syncClaudeAiSkills", True))
    if synced:
        notes.append("syncClaudeAiSkills is on: skills from the claude.ai account may also be listed in sessions")
    return {"plugins": plugins, "skills": skills, "synced": synced, "notes": notes}
