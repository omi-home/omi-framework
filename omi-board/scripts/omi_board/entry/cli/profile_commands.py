from ...profiles.use_cases.add_profile import add_profile as add_profile_case
from ...profiles.use_cases.edit_profile import edit_profile as edit_profile_case
from ...profiles.use_cases.move_profile import move_profile as move_profile_case
from ...profiles.use_cases.pick import pick as pick_case
from ...profiles.use_cases.pick import pick_for as pick_for_case
from ...profiles.use_cases.remove_profile import remove_profile as remove_profile_case
from ...shared.domain.errors import BoardError
from .. import wiring
from .args import _leaf, _now, _nullable
from .output import _profile_line


def _cmd_sc_profile_add(args, conn, root):
    p = add_profile_case(wiring.profiles_ports(conn), args.name, args.role, args.model, args.effort, args.actor, harness=args.harness,
                         account=None if args.no_account else _nullable(args.account), level=args.level,
                         off_hours=args.off_hours)
    return p, _profile_line(p)


def _cmd_sc_profile_edit(args, conn, root):
    fields = {k: getattr(args, k) for k in ("role", "model", "effort", "harness", "account", "rename", "level", "off_hours")
              if getattr(args, k) is not None}
    if "account" in fields:
        fields["account"] = _nullable(fields["account"])
    if args.no_account:
        fields["account"] = None
    if args.disable or args.enable:
        fields["enabled"] = args.enable
    p = edit_profile_case(wiring.profiles_ports(conn), args.name, args.actor, **fields)
    return p, _profile_line(p)


def _cmd_sc_profile_remove(args, conn, root):
    remove_profile_case(wiring.profiles_ports(conn), args.name, args.actor)
    return {"name": args.name, "removed": True}, f"{args.name}: removed"


def _cmd_sc_profile_move(args, conn, root):
    move_profile_case(wiring.profiles_ports(conn), args.name, args.position, args.actor)
    return _cmd_sc_profile_list(args, conn, root)


def _cmd_sc_profile_list(args, conn, root):
    data = wiring.profiles_ports(conn).profiles.all_profiles()
    return data, "\n".join(_profile_line(p) for p in data)


def _cmd_sc_pick(args, conn, root):
    """`pick <profile>` (a forced profile) or `pick --role R --level L [--exclude NAME]...` (the first profile of a
    level that can run, passing by the excluded ones)."""
    by_level = args.role is not None or args.level is not None
    if (args.profile is not None) == by_level or (by_level and (args.role is None or args.level is None)) \
            or (args.exclude and not by_level):
        raise BoardError("pick takes a profile name, or --role and --level")
    now = _now()
    from ...quota.use_cases import threshold_usage as threshold_usage_case
    from ...quota.use_cases.full_accounts import full_accounts
    from ...quota.use_cases.low_accounts import low_accounts
    usage = threshold_usage_case.threshold_usage(wiring.quota_ports(conn), now)
    low = low_accounts(wiring.quota_ports(conn), now)
    full = full_accounts(wiring.quota_ports(conn), now)
    data = (pick_case(wiring.profiles_ports(conn), args.profile, now, threshold_usage=usage, low=low, full=full)
            if args.profile is not None
            else pick_for_case(wiring.profiles_ports(conn), args.role, args.level, now, threshold_usage=usage,
                               low=low, full=full, exclude=frozenset(args.exclude or ())))
    return data, f"{data['profile']}: {data['account']} ({data['kind']}) {data['model']} {data['effort']}"


def register(ssub, common):
    profile = ssub.add_parser("profile", help="agent profiles: role, harness, model, effort, pinned account")
    psub = profile.add_subparsers(dest="profile_action", required=True)

    def profile_fields(pp, edit):
        pp.add_argument("name")
        for flag in ("role", "model", "effort"):
            pp.add_argument(f"--{flag}", required=not edit)
        pp.add_argument("--harness", default=None if edit else "claudecode")
        pp.add_argument("--level", default=None if edit else "medium", help="low, medium or high")
        pin = pp.add_mutually_exclusive_group()
        pin.add_argument("--account", help="pin an account ('none' unpins)")
        pin.add_argument("--no-account", action="store_true")
        pp.add_argument("--off-hours", help='local hours in which new work goes to another profile, e.g. "mon-fri 08:00-11:00,13:00-17:00" (\'none\' clears)')

    profile_fields(_leaf(psub, common, "add", _cmd_sc_profile_add, "add a profile"), edit=False)
    p = _leaf(psub, common, "edit", _cmd_sc_profile_edit, "change a profile")
    profile_fields(p, edit=True)
    p.add_argument("--rename")
    onoff = p.add_mutually_exclusive_group()
    onoff.add_argument("--disable", action="store_true", help="turn the profile off: runs never pick it")
    onoff.add_argument("--enable", action="store_true", help="turn the profile back on")
    _leaf(psub, common, "remove", _cmd_sc_profile_remove, "remove a profile").add_argument("name")
    p = _leaf(psub, common, "move", _cmd_sc_profile_move, "set a profile's position inside its role + level (1 = tried first)")
    p.add_argument("name"); p.add_argument("position")
    _leaf(psub, common, "list", _cmd_sc_profile_list, "list profiles")

    p = _leaf(ssub, common, "pick", _cmd_sc_pick, "the profile and account a run uses now: by profile name, or the first"
             " profile of --role and --level that can run ('quota:' error when none)")
    p.add_argument("profile", nargs="?"); p.add_argument("--role"); p.add_argument("--level")
    p.add_argument("--exclude", action="append", metavar="NAME",
                   help="pass this profile by (repeatable; only with --role and --level)")
