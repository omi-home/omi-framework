"""Claude Code adapter: the argv for a headless run or a resume, and the parsed `--output-format stream-json` result.

Everything that depends on Claude Code's flags or JSON shape lives here (spec 6.5, risk "flags change"). The
undocumented `rate_limit_event` lines are only collected here; omi-board's `quota.parse_event` reads them.
"""
import json
import re
import shutil
from pathlib import Path

from ...domain.errors import ConfigError
from ...domain.model_down import MODEL_DOWN

NAME = "claudecode"
TOKEN_ENV = "CLAUDE_CODE_OAUTH_TOKEN"
HOME = "/home/node/.claude"
OUTPUT = ["--output-format", "stream-json", "--verbose"]   # never --bare: it skips the OAuth token login
IMAGE_LAYER = ""   # Claude Code is in Dockerfile.base
RULES_FILE = "/ws/.claude/AGENTS.md"
SESSION_GONE = "No conversation found"   # stderr when --resume names a session it does not have
RESUME_ACROSS_ACCOUNTS = True   # spike S2 (2026-12-07): resuming account A's session with account B's token works
# Documented Claude Code message; the reset time is a lower bound ("3:45pm", "Dec 9, 3pm (Europe/Berlin)").
USAGE_LIMIT = re.compile(r"You['\u2019]ve hit your (?:[\w-]+ )?limit(?:\s*[\u00b7\u2219\u2022-]\s*resets\s+([^\n]+?))?\s*$",
                         re.M)
API_ERROR = re.compile(r"API Error: (\d{3})")   # the start of a failed run's text


def _flags(role: str) -> list[str]:
    return ["--dangerously-skip-permissions", "--plugin-dir", f"/opt/omi/{role}"]


def build_cmd(packet: str, role: str, model: str, effort: str) -> list[str]:
    prompt = f"Read {packet} and do the task it describes. Write the report file it names before you finish."
    return ["claude", "-p", prompt, *OUTPUT, "--model", model, "--effort", effort, *_flags(role)]


def resume_cmd(session_id: str, message_file: str, role: str, model: str, effort: str,
               account: dict | None = None) -> list[str]:
    """`--model`: a session whose first request failed names no model, and the CLI would take its default.
    `--effort`: a resume without it would run at the default (medium)."""
    report = "named in the task packet" if role == "engineer" else "it names"
    again = "Read the task packet again first: it may have changed. " if role in ("engineer", "reviewer") else ""
    prompt = (f"Read {message_file} and act on it. {again}"
              f"Update the report file {report} before you finish.")
    return ["claude", "-p", prompt, *OUTPUT, "--resume", session_id, "--model", model, "--effort", effort, *_flags(role)]


def env_for(account: dict, secret: str, role: str) -> dict[str, str]:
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


def files_for(role: str, account: dict, rules: str, model: str, effort: str) -> dict[str, str]:
    """Container path -> text, written before every run: the role's rules. `effort` is unused: the flag carries
    it."""
    return {RULES_FILE: rules}


def pack_skills(role_dir: Path, role: str, dest: Path) -> None:
    """The role's plugin copy, loaded with `--plugin-dir /opt/omi/<role>`. In a container Claude Code gives the
    SessionStart hook CLAUDE_PROJECT_DIR=/ws/<repo>, but `.omi/omi-setting.json` is in /ws: the packed
    SessionStart commands force CLAUDE_PROJECT_DIR=/ws (a shell assignment for that one command), so the hook
    finds the settings. The source stays as it is; a hooks file without SessionStart fails the build."""
    shutil.copytree(role_dir, dest / "omi" / role)
    hooks_path = dest / "omi" / role / "hooks" / "hooks.json"
    data = json.loads(hooks_path.read_text(encoding="utf-8"))
    commands = [hook for group in (data.get("hooks") or {}).get("SessionStart") or []
                for hook in group.get("hooks") or [] if isinstance(hook.get("command"), str)]
    if not commands:
        raise ConfigError(f"{hooks_path}: no SessionStart command in hooks/hooks.json")
    for hook in commands:
        hook["command"] = "CLAUDE_PROJECT_DIR=/ws " + hook["command"]
    hooks_path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8", newline="\n")


def can_resume(account: dict) -> bool:
    """A session goes on only through an account that speaks the Anthropic API."""
    return account["kind"] == "subscription" or account.get("protocol") == "anthropic-messages"


def session_gone(stdout: str, stderr: str) -> bool:
    return SESSION_GONE in (stderr or "")


def provider_unavailable(stdout: str, stderr: str) -> bool:
    """The model is down (`MODEL_DOWN`): another profile of the level may run. Only the `result` line of a failed
    run counts; assistant text and tool output may quote anything."""
    data = _result(_lines(stdout or ""))
    return bool(data and _failed(data) and _status(data) in MODEL_DOWN)


def start_locked(stdout: str, stderr: str) -> bool:
    """Claude Code has no SQLite lock at startup: never a retriable start (OMI-531)."""
    return False


def _empty(error: str) -> dict:
    return {"session_id": None, "ok": False, "input_tokens": None, "output_tokens": None, "cache_read_tokens": None,
            "cache_creation_tokens": None, "cost_usd": None, "duration_ms": None, "turns": None, "model": None,
            "error": error, "rate_limit_events": [], "usage_limit_text": None, "skills": {}}


def _lines(stdout: str) -> list[tuple[str, dict]]:
    """Each JSON object line with its text; hooks or warnings may print other lines."""
    out = []
    for line in stdout.strip().splitlines():
        try:
            data = json.loads(line)
        except ValueError:
            continue
        if isinstance(data, dict):
            out.append((line, data))
    return out


def _result(lines: list[tuple[str, dict]]) -> dict | None:
    return next((d for _, d in reversed(lines) if d.get("type") == "result"), None)


def _failed(data: dict) -> bool:
    return bool(data.get("is_error")) or data.get("subtype") not in (None, "success")


def _status(data: dict) -> int | None:
    """The HTTP status of a failed run: `api_error_status`, else the one its text starts with."""
    code = data.get("api_error_status")
    if code is not None:
        return code
    m = API_ERROR.match(str(data.get("result") or ""))
    return int(m.group(1)) if m else None


def _error(data: dict, model: str | None) -> str:
    text = str(data.get("result") or "")[:200]
    code = _status(data)
    if code in MODEL_DOWN:
        source = f" from {model}" if model else ""
        return f"HTTP {code}{source}: {text}"
    return f"{data.get('subtype')}: {text}"


def _usage_limit_text(result) -> dict | None:
    m = USAGE_LIMIT.search(str(result or ""))
    return {"resets": m.group(1)} if m else None


def _main_model(data: dict) -> str | None:
    """The model that cost the most: a run may also use a cheaper one (e.g. haiku for sub-tasks)."""
    usage = data.get("modelUsage")
    if not isinstance(usage, dict) or not usage:
        return None
    return max(usage, key=lambda m: (usage[m] or {}).get("costUSD") or 0)


def _skills(lines: list[tuple[str, dict]]) -> dict[str, int]:
    """Skill name -> calls, from the assistant lines' `Skill` tool_use blocks."""
    counts: dict[str, int] = {}
    for _, data in lines:
        content = (data.get("message") or {}).get("content") if data.get("type") == "assistant" else None
        for block in content if isinstance(content, list) else []:
            if isinstance(block, dict) and block.get("type") == "tool_use" and block.get("name") == "Skill":
                name = (block.get("input") or {}).get("skill")
                if isinstance(name, str) and name:
                    counts[name] = counts.get(name, 0) + 1
    return counts


def parse_result(stdout: str, model: str | None = None) -> dict:
    """The `result` line's fields, the raw `rate_limit_event` lines, the usage-limit text of a failed run, and the
    skills the run called (`skills`: name -> count). `model` is the one the run started on, for the error text of a
    model that is down; the `result` line names the models it used itself."""
    lines = _lines(stdout or "")
    events = [line for line, data in lines if data.get("type") == "rate_limit_event"]
    data = _result(lines)
    if data is None or "session_id" not in data:
        return {**_empty(f"harness printed no JSON result: {(stdout or '').strip()[:200]!r}"),
                "rate_limit_events": events, "skills": _skills(lines)}
    usage = data.get("usage") or {}
    failed = _failed(data)
    return {"session_id": data.get("session_id"), "ok": not failed,
            "input_tokens": usage.get("input_tokens"), "output_tokens": usage.get("output_tokens"),
            "cache_read_tokens": usage.get("cache_read_input_tokens"),
            "cache_creation_tokens": usage.get("cache_creation_input_tokens"),
            "cost_usd": data.get("total_cost_usd"), "duration_ms": data.get("duration_ms"),
            "turns": data.get("num_turns"), "model": _main_model(data),
            "error": _error(data, model) if failed else None,
            "rate_limit_events": events, "usage_limit_text": _usage_limit_text(data.get("result")) if failed else None,
            "skills": _skills(lines)}


def transcript_glob(session_id: str) -> str:
    return f"{HOME}/projects/*/{session_id}.jsonl"
