import sys

from ...accounts.domain.account_rules import KINDS
from ...accounts.use_cases import add_account as add_account_case, edit_account as edit_account_case, fetch_models, move_account as move_account_case, remove_account as remove_account_case, rest_account as rest_account_case, secret_of as secret_of_case, set_models as set_models_case
from ...settings.use_cases.show import show as show_case
from ...shared.domain.errors import BoardError
from .. import wiring
from .args import _leaf, _now, _nullable, _stdin_secret
from .output import _OFF_HINT, _account_line, _account_out, _usage_text


def _prices(args) -> dict:
    return {key: getattr(args, f"price_{key}") for key in ("input", "output", "cache_read", "cache_write")
            if getattr(args, f"price_{key}") is not None}


def _min_balance(value):
    """`--min-balance 5` -> 5.0; `none` clears."""
    value = _nullable(value)
    if value is None:
        return None
    try:
        return float(value)
    except ValueError:
        raise BoardError(f"min_balance '{value}' must be a number ≥ 0") from None


def _quota(args) -> dict:
    """The quota flags given; on edit `none` clears each."""
    fields = {k: _nullable(getattr(args, k)) for k in ("quota_source", "quota_url") if getattr(args, k) is not None}
    if args.min_balance is not None:
        fields["min_balance"] = _min_balance(args.min_balance)
    return fields


def _cmd_sc_account_add(args, conn, root):
    data, text = _account_out(add_account_case.add_account(wiring.accounts_ports(conn), args.name, args.kind, args.actor, protocol=args.protocol,
                                             auth_header=args.auth_header, base_url=args.base_url,
                                             secret=_stdin_secret(args.secret), prices=_prices(args),
                                             **_quota(args)))
    if args.kind == "subscription":
        text += "\n" + _OFF_HINT.format(name=args.name)
    return data, text


def _cmd_sc_account_edit(args, conn, root):
    fields = {k: getattr(args, k) for k in ("protocol", "auth_header", "base_url", "rename")
              if getattr(args, k) is not None}
    if args.secret is not None:
        fields["secret"] = _stdin_secret(args.secret)
    if args.enabled is not None:
        fields["enabled"] = args.enabled
    if prices := _prices(args):
        fields["prices"] = prices
    fields.update(_quota(args))
    return _account_out(edit_account_case.edit_account(wiring.accounts_ports(conn), args.name, args.actor, **fields))


def _cmd_sc_account_remove(args, conn, root):
    remove_account_case.remove_account(wiring.accounts_ports(conn), args.name, args.actor)
    return {"name": args.name, "removed": True}, f"{args.name}: removed"


def _cmd_sc_account_move(args, conn, root):
    move_account_case.move_account(wiring.accounts_ports(conn), args.name, args.priority, args.actor)
    return _cmd_sc_account_list(args, conn, root)


def _cmd_sc_account_list(args, conn, root):
    data = show_case(wiring.settings_ports(conn, root), _now())["accounts"]
    return data, "\n".join(_account_line(a) for a in data) or "(no accounts)"


def _cmd_sc_account_secret(args, conn, root):
    secret = secret_of_case.secret_of(wiring.accounts_ports(conn), args.name)
    return {"secret": secret}, secret


def _cmd_sc_account_rest(args, conn, root):
    rest_account_case.rest_account(wiring.accounts_ports(conn), args.name, _nullable(args.until), _nullable(args.error), args.actor)
    a = next(a for a in show_case(wiring.settings_ports(conn, root), _now())["accounts"] if a["name"] == args.name)
    return a, _account_line(a)


def _cmd_sc_account_usage(args, conn, root):
    if args.event != "-":
        raise BoardError("--event takes only '-' (read the stream-json lines from stdin)")
    from ...quota.use_cases import record as record_case
    data = record_case.record(wiring.quota_ports(conn), args.name, sys.stdin.read(), args.actor, _now(),
                              harness=args.harness)
    return data, f"{args.name}: " + (f"limited until {data['resets_at']}" if data["limited"] else "not limited")


def _cmd_sc_account_refresh(args, conn, root):
    """Runs outside the CLI transaction (see _run): the read waits on the network."""
    from ...quota.use_cases import refresh as refresh_case
    data = refresh_case.refresh(wiring.quota_ports(conn), args.name, args.actor, _now())
    return data, f"{_usage_text(args.name, data['usage'])} (via {data['source']})"


def _cmd_sc_account_models(args, conn, root):
    """With --fetch it runs outside the CLI transaction (see _run): the fetch waits on the network."""
    if args.fetch:
        if args.add or args.remove or args.fast is not None or args.no_fast:
            raise BoardError("--fetch only lists the provider's models: save them with --add in a second call")
        names = fetch_models.for_account(wiring.accounts_ports(conn), args.name)
        return {"models": names}, "\n".join(names) or "(no models)"
    fast = set_models_case.KEEP if args.fast is None and not args.no_fast else args.fast
    return _account_out(set_models_case.set_models(wiring.accounts_ports(conn), args.name, args.actor, add=args.add, remove=args.remove, fast=fast))


def register(ssub, common):
    account = ssub.add_parser("account", help="subscription and api accounts")
    asub = account.add_subparsers(dest="account_action", required=True)

    def account_fields(ap, edit):
        ap.add_argument("name")
        if not edit:
            ap.add_argument("--kind", required=True, choices=KINDS)
        ap.add_argument("--protocol"); ap.add_argument("--auth-header"); ap.add_argument("--base-url")
        ap.add_argument("--secret", help="only '-': read the secret from stdin")
        for price in ("input", "output", "cache-read", "cache-write"):
            ap.add_argument(f"--price-{price}", type=float, help="USD per million tokens")
        clear = "; 'none' clears it" if edit else ""
        ap.add_argument("--quota-source", help="where its quota is read from (ids in `squad-config show`)" + clear)
        ap.add_argument("--min-balance", help="skip the account at or under this balance, in the source's unit" + clear)
        ap.add_argument("--quota-url", help="https URL the source reads instead of its default" + clear)

    account_fields(_leaf(asub, common, "add", _cmd_sc_account_add, "add an account"), edit=False)
    p = _leaf(asub, common, "edit", _cmd_sc_account_edit, "change an account")
    account_fields(p, edit=True)
    p.add_argument("--rename")
    state = p.add_mutually_exclusive_group()
    state.add_argument("--enable", dest="enabled", action="store_const", const=True)
    state.add_argument("--disable", dest="enabled", action="store_const", const=False)
    _leaf(asub, common, "remove", _cmd_sc_account_remove, "remove an account").add_argument("name")
    p = _leaf(asub, common, "move", _cmd_sc_account_move, "set a subscription's priority (1 = tried first)")
    p.add_argument("name"); p.add_argument("priority")
    _leaf(asub, common, "list", _cmd_sc_account_list, "list accounts")
    _leaf(asub, common, "secret", _cmd_sc_account_secret, "print an account's secret").add_argument("name")
    p = _leaf(asub, common, "rest", _cmd_sc_account_rest, "mark an account resting until a time ('none' clears)")
    p.add_argument("name"); p.add_argument("--until", required=True); p.add_argument("--error", required=True)
    p = _leaf(asub, common, "usage", _cmd_sc_account_usage, "record the rate_limit_event lines of a run (stdin)")
    p.add_argument("name"); p.add_argument("--event", required=True, help="only '-': stream-json lines on stdin")
    p.add_argument("--harness", default="claudecode", help="the harness whose event lines these are")
    _leaf(asub, common, "refresh", _cmd_sc_account_refresh,
         "read an account's quota from its quota source now").add_argument("name")
    p = _leaf(asub, common, "models", _cmd_sc_account_models, "add or remove an account's models, set its fast model")
    p.add_argument("name")
    p.add_argument("--add", action="append", default=[]); p.add_argument("--remove", action="append", default=[])
    p.add_argument("--fetch", action="store_true", help="print the provider's model names (saves nothing)")
    fast = p.add_mutually_exclusive_group()
    fast.add_argument("--fast"); fast.add_argument("--no-fast", action="store_true")
