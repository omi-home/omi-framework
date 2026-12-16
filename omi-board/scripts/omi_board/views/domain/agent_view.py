EVENT_LIMIT = 30


def agent(runs, prefix):
    for r in reversed(runs):
        if (r["slot"] or "").startswith(prefix):
            return {k: r[k] for k in ("slot", "model", "effort", "profile", "harness", "account", "outcome", "at")}
    return None
