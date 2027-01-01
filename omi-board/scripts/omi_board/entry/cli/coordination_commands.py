from ...coordination.use_cases import live_signs as live_case, locks as locks_case, queue as queue_case
from ...items.domain.groups import is_group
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
    if args.action == "add":
        p = wiring.items_ports(conn)
        row = p.items.get_item(args.key)
        if is_group(row["kind"], p.items.child_statuses(row["id"])):
            raise BoardError(f"{args.key} has sub-tasks: it is never merged itself")
    {"add": queue_case.queue_add, "requeue": queue_case.queue_requeue,
     "done": queue_case.queue_done}[args.action](wiring.coordination_ports(conn), args.key, args.actor)
    return {"key": args.key}, f"{args.key}: queue {args.action}"


def _beat_error(item):
    return BoardError(f"live beat needs KEY=STATE[:<done>/<total>], got '{item}'")


def _parse_beat_item(item):
    key, sep, rest = item.partition("=")
    if not sep or not key or not rest:
        raise _beat_error(item)
    state, colon, count = rest.partition(":")
    if not colon:
        return key, state, None, None
    done_text, slash, total_text = count.partition("/")
    if not slash or not done_text.isdigit() or not total_text.isdigit():
        raise _beat_error(item)
    done, total = int(done_text), int(total_text)
    if done > total:
        raise _beat_error(item)
    return key, state, done, total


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
        key, state, done, total = _parse_beat_item(item)
        states[key] = (state, done, total)
    live_case.beat(wiring.coordination_ports(conn), states)
    return ({"states": {k: v[0] for k, v in states.items()}},
            ", ".join(f"{k}={v[0]}" + (f":{v[1]}/{v[2]}" if v[1] is not None else "")
                      for k, v in states.items()))


def register(sub, common, command):
    command("lock", _cmd_lock, "lock all of an item's files, or none").add_argument("key")
    command("unlock", _cmd_unlock, "release an item's file locks").add_argument("key")
    command("locks", _cmd_locks, "list held file locks")

    p = command("queue", _cmd_queue, "merge queue: add|next|requeue|done <KEY>, list")
    p.add_argument("action", choices=("add", "next", "requeue", "done", "list")); p.add_argument("key", nargs="?")

    p = command("live", _cmd_live, "signs of life: beat KEY=STATE ..., clear KEY ..., list")
    p.add_argument("action", choices=("beat", "clear", "list")); p.add_argument("items", nargs="*")
