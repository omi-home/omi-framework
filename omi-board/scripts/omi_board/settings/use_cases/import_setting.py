"""The one-time move of omi-setting.json `squad` onto the board."""
from ..domain.settings_rules import DEFAULTS, IMPORT_SETTINGS, check_setting
from ..ports import Ports
from ...profiles.domain.defaults import DEFAULT_PROFILES, QUALITY_CONTROL_PROFILE
from ...shared.domain.errors import BoardError


def import_setting(p: Ports, actor: str) -> dict:
    """Fill an empty board from the setting file. The file is rewritten last, inside the caller's transaction, so
    a failed write rolls the board back too. Returns the data dict for the CLI (see entry/cli/settings_commands._cmd_sc_import_setting)."""
    raw, setting = p.setting_file.read()
    if raw is None:
        return {"imported": False}
    if not isinstance(setting, dict) or "squad" not in setting:
        return {"imported": False}
    squad = setting["squad"]
    profiles = squad.get("profiles") or {} if isinstance(squad, dict) else None
    if not isinstance(profiles, dict) or not all(isinstance(x, dict) for x in profiles.values()):
        raise BoardError(".omi/omi-setting.json: squad.profiles must map names to objects")
    current = {"settings": p.settings.settings_values(), "profiles": p.profiles.all_profiles()}
    by_name = lambda items: sorted(items, key=lambda x: x["name"])   # noqa: E731
    if (p.accounts.has_accounts() or current["settings"] != DEFAULTS
            or by_name(current["profiles"]) != by_name([*DEFAULT_PROFILES, QUALITY_CONTROL_PROFILE])):
        raise BoardError("the board already holds squad config: import-setting only fills an empty one;"
                         " edit it with squad-config instead")
    for file_key, key in IMPORT_SETTINGS.items():
        if file_key in squad:
            p.settings.set_setting(key, check_setting(key, squad[file_key]), actor)
    defaults = [x["name"] for x in DEFAULT_PROFILES]
    for name, profile in profiles.items():
        fields = {"role": profile.get("role"), "model": profile.get("model"), "effort": profile.get("effort"),
                  "harness": profile.get("harness") or "claudecode"}
        if name in defaults:   # keeps its default level; a default the file leaves out stays as it is (off)
            p.profiles.edit_profile(name, actor, enabled=True, **fields)
        else:
            p.profiles.add_profile(name, fields.pop("role"), fields.pop("model"), fields.pop("effort"), actor,
                                   **fields)
    # The account gets only the models the file's profiles use.
    models = list(dict.fromkeys(str(x.get("model")).strip() for x in profiles.values()))
    account = p.accounts.add_default_account(actor, models)
    p.setting_file.rewrite(raw, setting)
    return {"imported": True, "settings": p.settings.settings_values(),
            "profiles": [x["name"] for x in p.profiles.all_profiles()],
            "account": account["name"], "has_secret": account["has_secret"], "enabled": account["enabled"]}
