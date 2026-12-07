"""Claude Code adapter: the argv for a headless run or a resume, and the parsed `--output-format json` result.

Everything that depends on Claude Code's flags or JSON shape lives here (spec 6.5, risk "flags change").
"""
import json

TOKEN_ENV = "CLAUDE_CODE_OAUTH_TOKEN"
HOME = "/home/node/.claude"


def _flags(role: str) -> list[str]:
    return ["--dangerously-skip-permissions", "--plugin-dir", f"/opt/omi/{role}"]


def build_cmd(packet: str, role: str, model: str, effort: str) -> list[str]:
    prompt = f"Read {packet} and do the task it describes. Write the report file it names before you finish."
    return ["claude", "-p", prompt, "--output-format", "json", "--model", model, "--effort", effort, *_flags(role)]


def resume_cmd(session_id: str, message_file: str, role: str) -> list[str]:
    prompt = (f"Read {message_file} and act on it. "
              "Update the report file named in the task packet before you finish.")
    return ["claude", "-p", prompt, "--output-format", "json", "--resume", session_id, *_flags(role)]


def env_for(account: dict, secret: str) -> dict[str, str]:
    """The env a run needs for the picked account (`squad-config pick`); the values never go into argv."""
    if account["kind"] == "subscription":
        return {TOKEN_ENV: secret}
    if account.get("protocol") != "anthropic-messages":
        raise ValueError(f"claudecode cannot use protocol {account.get('protocol')!r}")
    env = {"ANTHROPIC_BASE_URL": account["base_url"]} if account.get("base_url") else {}
    env["ANTHROPIC_API_KEY" if account.get("auth_header") == "x-api-key" else "ANTHROPIC_AUTH_TOKEN"] = secret
    env[TOKEN_ENV] = ""   # an empty token: claude must not fall back to a subscription login
    if account.get("fast_model"):
        env["ANTHROPIC_DEFAULT_HAIKU_MODEL"] = account["fast_model"]
    return env


def _empty(error: str) -> dict:
    return {"session_id": None, "ok": False, "input_tokens": None, "output_tokens": None, "cache_read_tokens": None,
            "cache_creation_tokens": None, "cost_usd": None, "duration_ms": None, "turns": None, "model": None,
            "error": error}


def _last_object(stdout: str) -> dict | None:
    """The result object is the last line; hooks or warnings may print lines before it."""
    for line in reversed(stdout.strip().splitlines()):
        try:
            data = json.loads(line)
        except ValueError:
            continue
        return data if isinstance(data, dict) else None
    return None


def _main_model(data: dict) -> str | None:
    """The model that cost the most: a run may also use a cheaper one (e.g. haiku for sub-tasks)."""
    usage = data.get("modelUsage")
    if not isinstance(usage, dict) or not usage:
        return None
    return max(usage, key=lambda m: (usage[m] or {}).get("costUSD") or 0)


def parse_result(stdout: str) -> dict:
    data = _last_object(stdout or "")
    if data is None or "session_id" not in data:
        return _empty(f"harness printed no JSON result: {(stdout or '').strip()[:200]!r}")
    usage = data.get("usage") or {}
    failed = bool(data.get("is_error")) or data.get("subtype") not in (None, "success")
    return {"session_id": data.get("session_id"), "ok": not failed,
            "input_tokens": usage.get("input_tokens"), "output_tokens": usage.get("output_tokens"),
            "cache_read_tokens": usage.get("cache_read_input_tokens"),
            "cache_creation_tokens": usage.get("cache_creation_input_tokens"),
            "cost_usd": data.get("total_cost_usd"), "duration_ms": data.get("duration_ms"),
            "turns": data.get("num_turns"), "model": _main_model(data),
            "error": f"{data.get('subtype')}: {str(data.get('result') or '')[:200]}" if failed else None}


def transcript_glob(session_id: str) -> str:
    return f"{HOME}/projects/*/{session_id}.jsonl"
