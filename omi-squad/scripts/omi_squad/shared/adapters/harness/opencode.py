"""OpenCode adapter: the argv for a headless run or a resume, its per-role config, and the parsed `--format json`
event stream. Everything that depends on OpenCode's flags or JSON shape lives here (spike, OpenCode 1.19.6).

shortcut: the effort goes to the provider as is; a provider that rejects a value (e.g. max) fails the run as
infra, map values per provider when one does. It rides in the config `files_for` writes before every run and
resume (the model entry's `options.reasoningEffort`); `--variant` alone sends nothing.

An account of an OpenCode Go plan (`provider_id`) runs under OpenCode's own provider id, for the session header Go
asks for. At a Go limit OpenCode waits for the reset, hours or days, and prints nothing: the plugin `GO_LIMIT_PLUGIN`
sees that wait, prints one `GoUsageLimit` error event with the reset time and ends the run, and `parse_result` reads
it as a usage limit. A plugin makes OpenCode first install `@opencode-ai/plugin` in its config folder (over 40 s);
it skips that when the folder has `node_modules/` and a package.json and package-lock.json naming the installed
version, so `files_for` writes them. These files stay in a container that an API-key account may use later, so the
plugin does nothing unless `env_for` set OMI_GO_LIMIT, which it does for a Go account only. The plugin relies on OpenCode's event
names: check it when VERSION changes.

OpenCode works out a run's cost from the price list in `~/.cache/opencode/models.json`; a container that has none starts with
the list built into OpenCode, where a new model costs 0, and has the right one only from its second start. `|| true`: without a
network the image still builds and only the cost of new models is missing. OpenCode creates `/tmp/opencode` at every start and
tells the agent to use it, so the root-owned folder left by the build is removed here and the first start as `node` makes its own."""
import json
import re
import shutil
import time
from pathlib import Path
from urllib.parse import urlsplit

from ...domain.model_down import MODEL_DOWN

NAME = "opencode"
HOME = "/home/node/.local/share/opencode"
RESUME_ACROSS_ACCOUNTS = True
KEY_ENV = "OPENCODE_API_KEY"
CONFIG = "/opt/omi/opencode"
PROTOCOL = "openai-chat"
VERSION = "1.19.6"
IMAGE_LAYER = f"ARG OPENCODE_VERSION={VERSION}\n" + """RUN apt-get update && apt-get install -y --no-install-recommends ripgrep && rm -rf /var/lib/apt/lists/*
RUN npm install -g opencode-ai@${OPENCODE_VERSION}
RUN XDG_CACHE_HOME=/home/node/.cache opencode models --refresh > /dev/null || true; rm -rf /tmp/opencode
RUN mkdir -p /home/node/.local/share/opencode /opt/omi/opencode \\
    && chown -R node:node /home/node /opt/omi/opencode
"""
GO_LIMIT = "GoUsageLimit"   # the error name the plugin prints
GO_LIMIT_PLUGIN = """import { writeSync } from "node:fs"
export const GoLimit = async () => ({
  event: async ({ event }) => {
    if (process.env.OMI_GO_LIMIT !== "1") return
    const s = event.type === "session.status" ? event.properties.status : null
    if (s?.type !== "retry" || s.action?.reason !== "account_rate_limit") return
    writeSync(1, JSON.stringify({ type: "error", timestamp: Date.now(), sessionID: event.properties.sessionID,
      error: { name: "GoUsageLimit", data: { message: s.message, statusCode: 429, resetsAt: new Date(s.next).toISOString() } } }) + "\\n")
    process.exit(1)
  },
})
"""


def provider_id(account: dict | None) -> str:
    """`opencode-go` for an account of an OpenCode Go plan, by its base URL; `omi` for every other one."""
    url = urlsplit((account or {}).get("base_url") or "")
    return "opencode-go" if url.hostname == "opencode.ai" and url.path.startswith("/inference/go/") else "omi"


def build_cmd(packet: str, role: str, model: str, effort: str) -> list[str]:
    """`model` and `effort` ride in the config `files_for` writes before every run and resume."""
    prompt = f"Read {packet} and do the task it describes. Write the report file it names before you finish."
    return ["opencode", "run", "--format", "json", prompt]


def resume_cmd(session_id: str, message_file: str, role: str, model: str, effort: str,
               account: dict | None = None) -> list[str]:
    """`-m`: a session remembers the provider it was made under and fails when the config lacks it. `effort` rides
    in the config `files_for` rewrote before the resume."""
    report = "named in the task packet" if role == "engineer" else "it names"
    again = "Read the task packet again first: it may have changed. " if role in ("engineer", "reviewer") else ""
    prompt = (f"Read {message_file} and act on it. {again}"
              f"Update the report file {report} before you finish.")
    return ["opencode", "run", "--format", "json", "--session", session_id,
            "-m", f"{provider_id(account)}/{model}", prompt]


def env_for(account: dict, secret: str, role: str) -> dict[str, str]:
    if account.get("protocol") != PROTOCOL:
        raise ValueError(f"opencode cannot use protocol {account.get('protocol')!r}")
    env = {KEY_ENV: secret, "XDG_CONFIG_HOME": f"{CONFIG}/{role}", "XDG_DATA_HOME": "/home/node/.local/share",
           "XDG_CACHE_HOME": "/home/node/.cache"}
    if provider_id(account) == "opencode-go":
        env["OMI_GO_LIMIT"] = "1"
    return env


def files_for(role: str, account: dict, rules: str, model: str, effort: str) -> dict[str, str]:
    provider = provider_id(account)
    config = {"$schema": "https://opencode.ai/config.json", "autoupdate": False, "share": "disabled",
              "instructions": [f"{CONFIG}/{role}/opencode/core.md"],
              "permission": {"edit": "allow", "bash": "allow", "external_directory": "allow", "webfetch": "deny"},
              "provider": {provider: {"npm": "@ai-sdk/openai-compatible", "name": provider,
                                      "options": {"baseURL": account["base_url"], "apiKey": "{env:" + KEY_ENV + "}"},
                                      "models": {model: {"options": {"reasoningEffort": effort}}}}},
              "model": f"{provider}/{model}"}
    base = f"{CONFIG}/{role}/opencode"
    files = {f"{base}/AGENTS.md": rules, f"{base}/opencode.json": json.dumps(config, indent=2) + "\n"}
    if provider == "omi":
        return files
    named = {"dependencies": {"@opencode-ai/plugin": VERSION}}
    lock = {"lockfileVersion": 3, "requires": True,
            "packages": {"": named, "node_modules/@opencode-ai/plugin": {"version": VERSION}}}
    return {**files, f"{base}/plugin/go-limit.js": GO_LIMIT_PLUGIN, f"{base}/node_modules/.keep": "",
            f"{base}/package.json": json.dumps(named, indent=2) + "\n",
            f"{base}/package-lock.json": json.dumps(lock, indent=2) + "\n"}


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

STREAM_TIMEOUT = re.compile(r"\bSSE read timed out\b", re.I)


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


def _live_errors(events: list[dict]) -> list[dict]:
    """The `error` events after the last `step_finish`; an earlier one was recovered from."""
    last_finish = max((i for i, e in enumerate(events) if e.get("type") == "step_finish"), default=-1)
    return [e for e in events[last_finish + 1:] if e.get("type") == "error"]


def _silent(events: list[dict]) -> bool:
    """The stream stopped inside a step with no error to say why, or only a read timeout: a step started after the
    last finished one."""
    kinds = [e.get("type") for e in events if e.get("type") in ("step_start", "step_finish")]
    return kinds[-1:] == ["step_start"] and all(STREAM_TIMEOUT.search(_error_message(e))
                                               for e in _live_errors(events))


def _silent_error(last: dict) -> str:
    """The error text of a silent run; `last` is its last event that is no `error`, whose `timestamp` is in milliseconds."""
    text = "opencode run did not finish: the model's stream went silent in an unfinished step"
    stamp = last.get("timestamp")
    if not isinstance(stamp, (int, float)) or isinstance(stamp, bool):
        return text
    return f"{text}, last event at {time.strftime('%H:%M:%S', time.gmtime(stamp / 1000))} UTC"


def _unavailable_events(errors: list[dict]) -> list[dict]:
    return [e for e in errors if _status_code(e) in MODEL_DOWN or PROVIDER_UNAVAILABLE.search(_error_message(e))]


def provider_unavailable(stdout: str, stderr: str) -> bool:
    """The model is down (`MODEL_DOWN`) or the gateway has no working credentials for its provider: another profile
    of the level may run. Only the error events and stderr count; a tool's output may quote anything."""
    return bool(_unavailable_events(_live_errors(_events(stdout))) or PROVIDER_UNAVAILABLE.search(stderr or ""))


def _go_limit(events: list[dict]) -> dict | None:
    """The usage limit the Go plugin printed. Only an error event's own `error` counts: a tool's output may quote
    anything."""
    for event in events:
        err = event.get("error")
        if event.get("type") == "error" and isinstance(err, dict) and err.get("name") == GO_LIMIT:
            data = err.get("data")
            resets = data.get("resetsAt") if isinstance(data, dict) else None
            return {"resets": resets if isinstance(resets, str) else None}
    return None


def parse_result(stdout: str, model: str | None = None) -> dict:
    """The run's totals and its error; `model` is the one it ran on, which no event names, for the error text."""
    events = _events(stdout)
    empty = {"session_id": None, "ok": False, "input_tokens": None, "output_tokens": None,
             "cache_read_tokens": None, "cache_creation_tokens": None, "cost_usd": None, "duration_ms": None,
             "turns": None, "model": None, "error": None, "rate_limit_events": [], "usage_limit_text": None,
             "skills": {}, "cut_off": False, "silent": False}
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
    live_errors = _live_errors(events)
    errors = [_error_message(e) for e in live_errors]
    silent = _silent(events)
    ended = finishes[-1].get("reason") if finishes and not errors and not silent else None
    ok = ended == "stop"
    cut_off = ended == "length"
    if silent:
        error = _silent_error(next(e for e in reversed(events) if e.get("type") != "error"))
    elif cut_off:
        tokens = finishes[-1].get("tokens") or {}
        error = (f"output limit: {tokens.get('reasoning') or 0} reasoning + "
                 f"{tokens.get('output') or 0} output tokens in one step")
    elif down := next((e for e in _unavailable_events(live_errors) if _status_code(e)), None):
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
            "turns": len(finishes), "skills": skills, "cut_off": cut_off, "silent": silent,
            "error": error, "usage_limit_text": _go_limit(events)}


def transcript_glob(session_id: str) -> str:
    return f"{HOME}/storage/session/*/{session_id}.json"
