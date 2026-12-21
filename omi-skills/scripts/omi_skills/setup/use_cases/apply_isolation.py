"""apply_isolation: turn off plugins and deny standalone skills, keeping every other key."""
from ..ports import ClaudeSettings


def apply_isolation(root, ids: list[str], claude: ClaudeSettings) -> list[str]:
    """Turn off plugins (ids with '@') and deny standalone skills; keep every other key.
    settings.local.json overrides settings.json, so a plugin it enables is turned off there too."""
    path, local = root / ".claude" / "settings.json", root / ".claude" / "settings.local.json"
    data, local_data = claude.strict(path), claude.strict(local)
    done, local_changed = [], False
    for i in ids:
        if "@" in i:
            data.setdefault("enabledPlugins", {})[i] = False
            done.append(f'enabledPlugins["{i}"] = false')
            if local_data.get("enabledPlugins", {}).get(i) is True:
                local_data["enabledPlugins"][i] = False
                local_changed = True
                done.append(f'enabledPlugins["{i}"] = false (settings.local.json)')
        else:
            deny = data.setdefault("permissions", {}).setdefault("deny", [])
            rule = f"Skill({i})"
            if rule not in deny:
                deny.append(rule)
            done.append(f"permissions.deny += {rule}")
    claude.write_json(path, data)
    if local_changed:
        claude.write_json(local, local_data)
    return done
