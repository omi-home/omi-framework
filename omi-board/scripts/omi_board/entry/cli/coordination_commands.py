from ...coordination.use_cases import live_signs as live_case, locks as locks_case, queue as queue_case
from ...shared.domain.errors import BoardError
from .. import wiring


def _cmd_lock(args, conn, root):
    paths = locks_case.lock(wiring.coordination_ports(conn), args.key, args.actor)
    return {"key": args.key, "paths": paths}, f"{args.key} holds {', '.join(paths) or 'no files'}"


def _cmd_unlock(args, conn, root):
    paths = locks_case.unlock(wiring.coordination_ports(conn), args.key, args.actor)
    return {"key": args.key, "paths": paths}, f"{args.key} released {', '.join(paths) or 'nothing'}"


def _cmd_locks(args, conn, root):
    data = locks_case.locks(wiring.coordination_ports(conn))
    return data, "\n".join(f"{l['repo'] or '.'}/{l['path']}  {l['key']}" for l in data) or "(no locks)"


def _cmd_queue(args, conn, root):
    if args.action == "list":
        data = queue_case.queue_list(wiring.coordination_ports(conn))
        return data, "\n".join(f"{q['position']}. {q['key']}  {q['state']}" for q in data) or "(queue empty)"
    if args.action == "next":
        key = queue_case.queue_next(wiring.coordination_ports(conn), args.actor)
        if key is None:
            raise BoardError("merge queue empty or busy")
        return {"key": key}, key
    if not args.key:
        raise BoardError(f"queue {args.action} needs an item key")
    {"add": queue_case.queue_add, "requeue": queue_case.queue_requeue,
     "done": queue_case.queue_done}[args.action](wiring.coordination_ports(conn), args.key, args.actor)
    return {"key": args.key}, f"{args.key}: queue {args.action}"


def _cmd_live(args, conn, root):
    if args.action == "list":
        data = live_case.live_signs(wiring.coordination_ports(conn))
        return data, "\n".join(f"{k}  {v['state']}  {v['at']}" for k, v in data.items()) or "(no live signs)"
    if args.action == "clear":
        if not args.items:
            raise BoardError("live clear needs an item key")
        live_case.clear(wiring.coordination_ports(conn), args.items)
        return {"keys": args.items}, f"cleared {', '.join(args.items)}"
    if not args.items:
        raise BoardError("live beat needs KEY=STATE")
    states = {}
    for item in args.items:
        key, sep, state = item.partition("=")
        if not sep or not key or not state:
            raise BoardError(f"live beat needs KEY=STATE, got '{item}'")
        states[key] = state
    live_case.beat(wiring.coordination_ports(conn), states)
    return {"states": states}, ", ".join(f"{k}={v}" for k, v in states.items())


def register(sub, common, command):
    command("lock", _cmd_lock, "lock all of an item's files, or none").add_argument("key")
    command("unlock", _cmd_unlock, "release an item's file locks").add_argument("key")
    command("locks", _cmd_locks, "list held file locks")

    p = command("queue", _cmd_queue, "merge queue: add|next|requeue|done <KEY>, list")
    p.add_argument("action", choices=("add", "next", "requeue", "done", "list")); p.add_argument("key", nargs="?")

    p = command("live", _cmd_live, "signs of life: beat KEY=STATE ..., clear KEY ..., list")
    p.add_argument("action", choices=("beat", "clear", "list")); p.add_argument("items", nargs="*")
