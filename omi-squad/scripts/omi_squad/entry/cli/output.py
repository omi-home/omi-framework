"""CLI output: stop lines and the exit code a set of stops or one outcome maps to."""
from ...pipeline.domain.stops import needs_main

EXIT_NEEDS_MAIN = 10
OUTCOME_EXIT = {"ok": 0, "merged": 0, "infra": 3}


def _outcome_out(key, kind, detail):
    """One stop line; exit 0 when nothing needs main, 3 for infrastructure, 10 when main must decide."""
    text = f"{key} {kind}" + (f": {detail}" if detail else "")
    return {"key": key, "kind": kind, "detail": detail}, text, OUTCOME_EXIT.get(kind, EXIT_NEEDS_MAIN)


def _stop_line(s):
    return f"{s.key} {s.kind}" + (f": {s.detail}" if s.detail else "")


def _print_stop(stop):
    print(_stop_line(stop), flush=True)


def _stops_out(stops, streamed=()):
    """One line per stop not already streamed; exit 3 if any infrastructure stop, else 10 if main must
    decide, else 0."""
    data = [{"key": s.key, "kind": s.kind, "detail": s.detail} for s in stops]
    text = "\n".join(_stop_line(s) for s in stops if s not in streamed)
    code = 3 if any(s.kind == "infra" for s in stops) else EXIT_NEEDS_MAIN if any(map(needs_main, stops)) else 0
    return data, text if text or stops else "(nothing to run)", code


def _run_out(args, run, *a, **kw):
    """Run pipelines; without --json each stop line is printed (and flushed) the moment its task stops, and
    any stop `finish` adds afterwards (a drained hand-queued merge) is printed here."""
    streamed = not args.json
    seen = []

    def on_stop(stop):
        seen.append(stop)
        _print_stop(stop)
    stops = run(*a, on_stop=on_stop if streamed else None, **kw)
    return _stops_out(stops, streamed=seen)
