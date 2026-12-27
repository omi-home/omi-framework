"""OpenCode adapter: the argv for a headless run or a resume, its per-role config, and the parsed `--format json`
event stream. Everything that depends on OpenCode's flags or JSON shape lives here (spike, OpenCode 1.19.6).

shortcut: the effort goes to the provider as is; a provider that rejects a value (e.g. max) fails the run as
infra, map values per provider when one does. It rides in the config `files_for` writes before every run and
resume (the model entry's `options.reasoningEffort`); `--variant` alone sends nothing."""
import json
import re
import shutil
from pathlib import Path

NAME = "opencode"
HOME = "/home/node/.local/share/opencode"
RESUME_ACROSS_ACCOUNTS = True
KEY_ENV = "OPENCODE_API_KEY"
CONFIG = "/opt/omi/opencode"
PROTOCOL = "openai-chat"
IMAGE_LAYER = """ARG OPENCODE_VERSION=1.19.6
RUN apt-get update && apt-get install -y --no-install-recommends ripgrep && rm -rf /var/lib/apt/lists/*
RUN npm install -g opencode-ai@${OPENCODE_VERSION}
RUN mkdir -p /home/node/.local/share/opencode /opt/omi/opencode \\
    && chown -R node:node /home/node /opt/omi/opencode
"""


def build_cmd(packet: str, role: str, model: str, effort: str) -> list[str]:
    """`effort` rides in the config `files_for` writes before every run and resume; the argv is unchanged."""
    prompt = f"Read {packet} and do the task it describes. Write the report file it names before you finish."
    return ["opencode", "run", "--format", "json", "-m", f"omi/{model}", prompt]


def resume_cmd(session_id: str, message_file: str, role: str, effort: str) -> list[str]:
    """`effort` is accepted for the shared adapter contract; the resume reads the config `files_for` rewrote
    before it, which carries the new effort (and keeps the model)."""
    report = "named in the task packet" if role == "engineer" else "it names"
    again = "Read the task packet again first: it may have changed. " if role in ("engineer", "reviewer") else ""
    prompt = (f"Read {message_file} and act on it. {again}"
              f"Update the report file {report} before you finish.")
    return ["opencode", "run", "--format", "json", "--session", session_id, prompt]


def env_for(account: dict, secret: str, role: str) -> dict[str, str]:
    if account.get("protocol") != PROTOCOL:
        raise ValueError(f"opencode cannot use protocol {account.get('protocol')!r}")
    return {KEY_ENV: secret, "XDG_CONFIG_HOME": f"{CONFIG}/{role}", "XDG_DATA_HOME": "/home/node/.local/share",
            "XDG_CACHE_HOME": "/home/node/.cache"}


def files_for(role: str, account: dict, rules: str, model: str, effort: str) -> dict[str, str]:
    config = {"$schema": "https://opencode.ai/config.json", "autoupdate": False, "share": "disabled",
              "instructions": [f"{CONFIG}/{role}/opencode/core.md"],
              "permission": {"edit": "allow", "bash": "allow", "external_directory": "allow", "webfetch": "deny"},
              "provider": {"omi": {"npm": "@ai-sdk/openai-compatible", "name": "omi",
                                   "options": {"baseURL": account["base_url"], "apiKey": "{env:" + KEY_ENV + "}"},
                                   "models": {model: {"options": {"reasoningEffort": effort}}}}},
              "model": f"omi/{model}"}
    base = f"{CONFIG}/{role}/opencode"
    return {f"{base}/AGENTS.md": rules, f"{base}/opencode.json": json.dumps(config, indent=2) + "\n"}


def pack_skills(role_dir: Path, role: str, dest: Path) -> None:
    for skill in sorted((role_dir / "skills").iterdir()):
        if skill.is_dir():
            shutil.copytree(skill, dest / "omi" / "opencode" / role / "opencode" / "skills" / skill.name)
    # The role's core.md, without the `Project: {stack}` line (and the blank line after it, when
    # there is one): nothing renders it there, so the placeholder would reach the agent as literal text.
    lines = (role_dir / "core" / "core.md").read_text(encoding="utf-8").splitlines()
    for i, line in enumerate(lines):
        if line.startswith("Project:"):
            del lines[i]
            if i < len(lines) and not lines[i]:
                del lines[i]
            break
    target = dest / "omi" / "opencode" / role / "opencode" / "core.md"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")


def can_resume(account: dict) -> bool:
    return account.get("protocol") == PROTOCOL


def _events(stdout: str) -> list[dict]:
    out = []
    for line in (stdout or "").strip().splitlines():
        try:
            data = json.loads(line)
        except ValueError:
            continue
        if isinstance(data, dict):
            out.append(data)
    return out


SESSION_MISSING = re.compile(r"session.*not found", re.I)


def session_gone(stdout: str, stderr: str) -> bool:
    """The harness says the session is missing; a bad key or an unreachable gateway is a failed run instead."""
    if any(e.get("sessionID") for e in _events(stdout)):
        return False
    return bool(SESSION_MISSING.search(f"{stdout or ''}\n{stderr or ''}"))


DATABASE_LOCKED = re.compile(r"database is locked|Failed query:", re.I)

PROVIDER_UNAVAILABLE = re.compile(r"no active credentials for provider|provider .*(unavailable|not available)", re.I)
MODEL_DOWN = (502, 503, 504, 529)   # 429 is a usage limit, not a model that is down


def start_locked(stdout: str, stderr: str) -> bool:
    """The start died before any event while creating or opening the shared home volume's SQLite database:
    on its lock (OMI-531), or on a schema query when two engineers start at the same moment on a new
    volume and the loser gets `Failed query:` creating the schema (OMI-557). The run may be retried.
    With an event the agent already ran -- even one quoting the text -- so never."""
    if _events(stdout):
        return False
    return bool(DATABASE_LOCKED.search(f"{stdout or ''}\n{stderr or ''}"))


def _error_message(event: dict) -> str:
    err = event.get("error") or event.get("part") or {}
    if isinstance(err, dict):
        data = err.get("data") if isinstance(err.get("data"), dict) else {}
        err = data.get("message") or err.get("message") or err.get("name") or ""
    return str(err or "error event")


def _status_code(event: dict) -> int | None:
    """The HTTP status code of an error event (`error.data.statusCode`)."""
    err = event.get("error")
    data = err.get("data") if isinstance(err, dict) else None
    code = data.get("statusCode") if isinstance(data, dict) else None
    return code if isinstance(code, int) else None


def _unavailable_events(events: list[dict]) -> list[dict]:
    return [e for e in events if e.get("type") == "error" and
            (_status_code(e) in MODEL_DOWN or PROVIDER_UNAVAILABLE.search(_error_message(e)))]


def provider_unavailable(stdout: str, stderr: str) -> bool:
    """The model is down (`MODEL_DOWN`) or the gateway has no working credentials for its provider: another profile
    of the level may run. Only the error events and stderr count; a tool's output may quote anything."""
    return bool(_unavailable_events(_events(stdout)) or PROVIDER_UNAVAILABLE.search(stderr or ""))


def parse_result(stdout: str, model: str | None = None) -> dict:
    """The run's totals and its error; `model` is the one it ran on, which no event names, for the error text."""
    events = _events(stdout)
    empty = {"session_id": None, "ok": False, "input_tokens": None, "output_tokens": None,
             "cache_read_tokens": None, "cache_creation_tokens": None, "cost_usd": None, "duration_ms": None,
             "turns": None, "model": None, "error": None, "rate_limit_events": [], "usage_limit_text": None,
             "skills": {}, "cut_off": False}
    if not events:
        detail = " ".join((stdout or "").split())[:200]
        return {**empty, "error": f"opencode run did not finish: {detail}"}
    finishes = [e.get("part") or {} for e in events if e.get("type") == "step_finish"]
    totals = {"input": 0, "output": 0, "read": 0, "write": 0, "cost": 0.0}
    for part in finishes:
        tokens = part.get("tokens") or {}
        cache = tokens.get("cache") or {}
        totals["input"] += tokens.get("input") or 0
        totals["output"] += (tokens.get("output") or 0) + (tokens.get("reasoning") or 0)
        totals["read"] += cache.get("read") or 0
        totals["write"] += cache.get("write") or 0
        totals["cost"] += part.get("cost") or 0
    skills: dict[str, int] = {}
    for e in events:
        part = e.get("part") or {}
        if e.get("type") == "tool_use" and part.get("tool") == "skill":
            name = ((part.get("state") or {}).get("input") or {}).get("name")
            if isinstance(name, str) and name:
                skills[name] = skills.get(name, 0) + 1
    stamps = [e["timestamp"] for e in events if isinstance(e.get("timestamp"), (int, float)) and not isinstance(e["timestamp"], bool)]
    duration_ms = int(stamps[-1] - stamps[0]) if len(stamps) >= 2 else None
    errors = [_error_message(e) for e in events if e.get("type") == "error"]
    ok = bool(finishes) and finishes[-1].get("reason") == "stop" and not errors
    cut_off = bool(finishes) and finishes[-1].get("reason") == "length" and not errors
    if cut_off:
        tokens = finishes[-1].get("tokens") or {}
        error = (f"output limit: {tokens.get('reasoning') or 0} reasoning + "
                 f"{tokens.get('output') or 0} output tokens in one step")
    elif down := next((e for e in _unavailable_events(events) if _status_code(e)), None):
        source = f" from {model}" if model else ""
        error = f"HTTP {_status_code(down)}{source}: {' '.join(_error_message(down).split())[:200]}"
    elif not ok:
        detail = errors[0] if errors else (stdout or "").strip()[-200:]
        detail = " ".join(detail.split())[:200]
        error = f"opencode run did not finish: {detail}"
    else:
        error = None
    return {**empty, "duration_ms": duration_ms, "session_id": next((e["sessionID"] for e in events if e.get("sessionID")), None), "ok": ok, "input_tokens": totals["input"],
            "output_tokens": totals["output"], "cache_read_tokens": totals["read"],
            "cache_creation_tokens": totals["write"], "cost_usd": totals["cost"] if totals["cost"] > 0 else None,
            "turns": len(finishes), "skills": skills, "cut_off": cut_off,
            "error": error}


def transcript_glob(session_id: str) -> str:
    return f"{HOME}/storage/session/*/{session_id}.json"
