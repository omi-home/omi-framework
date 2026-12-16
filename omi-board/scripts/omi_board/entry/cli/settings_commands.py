from ...settings.domain.settings_rules import DEFAULTS
from ...settings.use_cases.import_setting import import_setting as import_setting_case
from ...settings.use_cases.set_setting import set_setting as set_setting_case
from ...settings.use_cases.show import show as show_case
from .. import wiring
from .args import _leaf, _now
from .output import _OFF_HINT, _account_line, _profile_line


def _cmd_sc_show(args, conn, root):
    data = show_case(wiring.settings_ports(conn, root), _now())
    lines = [f"{k}: {v}" for k, v in data["settings"].items()]
    lines += ["accounts:", *(f"  {_account_line(a)}" for a in data["accounts"])]
    lines += ["profiles:", *(f"  {_profile_line(p)}" for p in data["profiles"])]
    return data, "\n".join(lines)


def _cmd_sc_set(args, conn, root):
    set_setting_case(wiring.settings_ports(conn, root), args.key, args.value, args.actor)
    value = show_case(wiring.settings_ports(conn, root), _now())["settings"][args.key]
    return {"key": args.key, "value": value}, f"{args.key}: {value}"


def _cmd_sc_import_setting(args, conn, root):
    """One-time move of omi-setting.json `squad` onto the board. The file is rewritten last, inside the board
    transaction, so a failed write rolls the board back too."""
    data = import_setting_case(wiring.settings_ports(conn, root), args.actor)
    if not data["imported"]:
        return data, "no .omi/omi-setting.json: nothing to import" if not (root / ".omi/omi-setting.json").is_file() \
            else "no squad section in .omi/omi-setting.json: nothing to import"
    enabled = data.pop("enabled")
    text = (f"imported squad settings and profiles {', '.join(data['profiles'])}; account default "
            f"({'with' if data['has_secret'] else 'without'} a secret); backup omi-setting.json.bak")
    if not enabled:
        text += "\n" + _OFF_HINT.format(name=data["account"])
    return data, text


def register(ssub, common):
    _leaf(ssub, common, "show", _cmd_sc_show, "settings, accounts (secret hints only) and profiles")
    p = _leaf(ssub, common, "set", _cmd_sc_set, f"set one of {', '.join(DEFAULTS)}")
    p.add_argument("key"); p.add_argument("value")


def register_import_setting(ssub, common):
    _leaf(ssub, common, "import-setting", _cmd_sc_import_setting,
         "move .omi/omi-setting.json `squad` onto an empty board (backup omi-setting.json.bak). "
         "Run it only once omi-squad reads its config from the board.")
