from ..domain.settings_rules import check_setting
from ..ports import Ports


def set_setting(p: Ports, key: str, value, actor: str) -> None:
    p.settings.set_setting(key, check_setting(key, value), actor)
