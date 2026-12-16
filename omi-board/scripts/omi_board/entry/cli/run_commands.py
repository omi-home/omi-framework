from ...runs.domain.run_fields import COLUMNS, skills_json
from ...runs.use_cases import list_runs as list_runs_case, record_run
from ...shared.domain.errors import BoardError
from .. import wiring


def _cmd_agent_run(args, conn, root):
    if args.action in ("add", "start"):
        if not args.key:
            raise BoardError(f"agent-run {args.action} needs an item key")
        fields = {column: getattr(args, column) for column in COLUMNS
                  if column not in ("harness_session", "cost_usd", "skills") and getattr(args, column) is not None}
        fields.update({c: v for c, v in (("harness_session", args.session), ("cost_usd", args.cost)) if v is not None})
        if args.skills is not None:
            fields["skills"] = skills_json(args.skills)
        if args.action == "start":
            run_id = record_run.start_run(wiring.runs_ports(conn), args.key, **fields)
            return {"key": args.key, "run": run_id}, f"{args.key}: run {run_id} started"
        if args.run_id is not None:
            record_run.finish_run(wiring.runs_ports(conn), args.key, args.run_id, **fields)
            return {"key": args.key, "run": args.run_id}, f"{args.key}: run {args.run_id} updated"
        run_id = record_run.add_run(wiring.runs_ports(conn), args.key, **fields)
        return {"key": args.key, "run": run_id}, f"{args.key}: run {run_id} recorded"
    data = {"runs": list_runs_case.list_runs(wiring.runs_ports(conn), args.key), "totals": list_runs_case.totals(wiring.runs_ports(conn), args.key)}
    t = data["totals"]
    text = (f"{t['runs']} runs, input {t['input_tokens']}, output {t['output_tokens']}, "
            f"cache read {t['cache_read_tokens']}, cache creation {t['cache_creation_tokens']}, ${t['cost_usd']}")
    return data, text


def register(sub, common, command):
    p = command("agent-run", _cmd_agent_run, "agent-run start|add <KEY> [--run <id>] [--slot ... --outcome], list [<KEY>]")
    p.add_argument("action", choices=("start", "add", "list")); p.add_argument("key", nargs="?")
    for flag in ("slot", "profile", "harness", "model", "effort", "session", "outcome", "account"):
        p.add_argument(f"--{flag}")
    for flag in ("input-tokens", "output-tokens", "cache-read-tokens", "cache-creation-tokens", "duration-ms"):
        p.add_argument(f"--{flag}", type=int)
    p.add_argument("--cost", type=float, help="USD")
    p.add_argument("--run", dest="run_id", type=int, help="add: update this run (from start) instead of inserting")
    p.add_argument("--skills", help='JSON object of skill name -> count, e.g. \'{"omi-skills:execute": 1}\'')
