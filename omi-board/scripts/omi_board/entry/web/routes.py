"""The settings write API: field checks and the route table behind the server's write path."""
from datetime import datetime, timezone

from ...accounts.use_cases import add_account as add_account_case, edit_account as edit_account_case, fetch_models, move_account as move_account_case, remove_account as remove_account_case, set_models as set_models_case
from ...entry import wiring
from ...profiles.use_cases.add_profile import add_profile as add_profile_case
from ...profiles.use_cases.edit_profile import edit_profile as edit_profile_case
from ...profiles.use_cases.move_profile import move_profile as move_profile_case
from ...profiles.use_cases.remove_profile import remove_profile as remove_profile_case
from ...quota.use_cases import refresh as quota_refresh
from ...settings.use_cases.set_setting import set_setting as set_setting_case
from ...shared.domain.errors import BoardError
from ...shared.domain.stamps import utc_stamp

ACTOR = "web"


def _is_str_list(value) -> bool:
    return isinstance(value, list) and all(isinstance(v, str) for v in value)


# JSON type of every body field, checked before the use case sees it: "false" or "x" (a list of chars) never slips in.
_TYPES = {
    **dict.fromkeys(("kind", "role", "model", "effort", "level"), ("a string", lambda v: isinstance(v, str))),
    **dict.fromkeys(("protocol", "auth_header", "base_url", "secret", "account", "harness", "fast", "quota_source",
                     "quota_url", "off_hours"),
                    ("a string or null", lambda v: v is None or isinstance(v, str))),
    # A "/" would make the name unreachable by the /api/settings/<entity>/<name> routes.
    "name": ("a string without '/'", lambda v: isinstance(v, str) and "/" not in v),
    "rename": ("a string without '/' or null", lambda v: v is None or (isinstance(v, str) and "/" not in v)),
    "enabled": ("true or false", lambda v: isinstance(v, bool)),
    "prices": ("an object or null", lambda v: v is None or isinstance(v, dict)),
    "min_balance": ("a number or null",
                    lambda v: v is None or (isinstance(v, (int, float)) and not isinstance(v, bool))),
    "add": ("a list of strings", _is_str_list),
    "remove": ("a list of strings", _is_str_list),
    "value": ("a string, whole number or true/false", lambda v: isinstance(v, (str, int))),   # bool is an int
    **dict.fromkeys(("priority", "position"),
                    ("a whole number", lambda v: isinstance(v, (str, int)) and not isinstance(v, bool))),
}


def _fields(body: dict, allowed: set, required: tuple = ()) -> dict:
    """The body's keys checked against a route's fields and _TYPES: a missing, unknown or mistyped key is a
    BoardError."""
    missing = [k for k in required if k not in body]
    if missing:
        raise BoardError(f"missing field {', '.join(missing)}")
    unknown = set(body) - allowed - set(required)
    if unknown:
        raise BoardError(f"unknown field {', '.join(sorted(unknown))}")
    for key, value in body.items():
        label, ok = _TYPES[key]
        if not ok(value):
            raise BoardError(f"field {key} must be {label}")
    return body


_ACCOUNT_ADD = {"protocol", "auth_header", "base_url", "secret", "prices", "quota_source", "min_balance", "quota_url"}
_ACCOUNT_EDIT = {"secret", "base_url", "protocol", "auth_header", "enabled", "prices", "rename", "quota_source",
                 "min_balance", "quota_url"}
_PROFILE_EDIT = {"role", "harness", "model", "effort", "account", "rename", "level", "enabled", "off_hours"}


def _models(conn, body, name):
    body = _fields(body, {"add", "remove", "fast"})
    set_models_case.set_models(wiring.accounts_ports(conn), name, ACTOR, add=body.get("add") or (), remove=body.get("remove") or (),
                            fast=body.get("fast", set_models_case.KEEP))


def _refresh(conn, body, name):
    """⟳: runs outside the request transaction (see _write): quota.refresh waits on the network."""
    _fields(body, set())
    quota_refresh.refresh(wiring.quota_ports(conn), name, ACTOR, _now())


def _fetch_models(conn, body, name):
    """Runs outside the request transaction (see _write) and answers the names instead of the show: nothing is saved."""
    _fields(body, set())
    return {"models": fetch_models.for_account(wiring.accounts_ports(conn), name)}


# (method, path regex, handler(conn, body, *groups)).
_ROUTES = [
    ("PUT", r"/api/settings/setting/([^/]+)",
     lambda conn, body, key: set_setting_case(wiring.settings_ports(conn), key, _fields(body, set(), ("value",))["value"], ACTOR)),
    ("POST", r"/api/settings/account",
     lambda conn, body: add_account_case.add_account(wiring.accounts_ports(conn), actor=ACTOR, **_fields(body, _ACCOUNT_ADD, ("name", "kind")))),
    ("PUT", r"/api/settings/account/([^/]+)",
     lambda conn, body, name: edit_account_case.edit_account(wiring.accounts_ports(conn), name, ACTOR, **_fields(body, _ACCOUNT_EDIT))),
    ("DELETE", r"/api/settings/account/([^/]+)",
     lambda conn, body, name: remove_account_case.remove_account(wiring.accounts_ports(conn), name, ACTOR)),
    ("PUT", r"/api/settings/account/([^/]+)/priority",
     lambda conn, body, name: move_account_case.move_account(
         wiring.accounts_ports(conn), name, _fields(body, set(), ("priority",))["priority"], ACTOR)),
    ("PUT", r"/api/settings/account/([^/]+)/models", _models),
    ("POST", r"/api/settings/profile",
     lambda conn, body: add_profile_case(
         wiring.profiles_ports(conn), actor=ACTOR, **_fields(body, {"harness", "account", "level", "off_hours"}, ("name", "role", "model", "effort")))),
    ("PUT", r"/api/settings/profile/([^/]+)",
     lambda conn, body, name: edit_profile_case(wiring.profiles_ports(conn), name, ACTOR, **_fields(body, _PROFILE_EDIT))),
    ("PUT", r"/api/settings/profile/([^/]+)/position",
     lambda conn, body, name: move_profile_case(
         wiring.profiles_ports(conn), name, _fields(body, set(), ("position",))["position"], ACTOR)),
    ("DELETE", r"/api/settings/profile/([^/]+)",
     lambda conn, body, name: remove_profile_case(wiring.profiles_ports(conn), name, ACTOR)),
    ("POST", r"/api/settings/account/([^/]+)/probe", _refresh),
    ("POST", r"/api/settings/account/([^/]+)/fetch-models", _fetch_models),
]


def _now() -> str:
    return utc_stamp(datetime.now(timezone.utc).isoformat())
