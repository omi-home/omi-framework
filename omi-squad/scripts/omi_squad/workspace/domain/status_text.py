"""What main may not run, and the `status` text."""
MAIN_DENY = ["omi-skills:execute", "omi-skills:lean", "omi-skills:debug", "omi-skills:backend",
             "omi-skills:database", "omi-skills:e2e", "omi-skills:commit", "omi-skills:review", "omi-skills:audit",
             "omi-skills:quality-control"]


def _stage(item: dict) -> str:
    if item["stage"] == "waiting":
        return f"waiting ({item.get('last_stop') or '?'})"
    return item["stage"] or "-"


def status_text(status: dict) -> str:
    width = max([8] + [len(_stage(i)) for i in status["items"]])
    lines = [f"{i['key']:<10} {i['status']:<12} {_stage(i):<{width}} {i['assignee'] or '-':<8} "
             f"try {i['attempts']}  in {i['input_tokens']} out {i['output_tokens']}  ${i['cost_usd']}"
             + (f" (+{i.get('unpriced', 0)} unpriced)" if i.get("unpriced") else "")
             + ("  skills " + " ".join(f"{name.removeprefix('omi-skills:')}×{count}"
                                       for name, count in i["skills"].items()) if i["skills"] else "")
             for i in status["items"]] or ["(no task has started)"]
    t = status["totals"]
    lines.append(f"total: {t['runs']} runs, in {t['input_tokens']}, out {t['output_tokens']}, "
                 f"cache read {t['cache_read_tokens']}, ${t['cost_usd']}"
                 + (f" (+{t.get('unpriced', 0)} unpriced)" if t.get("unpriced") else ""))
    d = status["docker"]
    lines.append("docker: daemon off" if d is None else
                 f"docker: {d['containers']} containers, {d['volumes']} volumes, "
                 f"images {d['image_bytes'] / 1e9:.1f} GB")
    lines += [f"kept {k['key']}: {k['reason']}" for k in status["kept"]]
    lines += [f"orphaned {o['key']}: stage {o['stage']}, no live squad command; resume: {o['resume']}"
              for o in status.get("orphaned", [])]
    return "\n".join(lines)
