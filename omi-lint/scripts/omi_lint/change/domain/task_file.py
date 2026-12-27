"""`lint.json`, the task a change is judged against, parsed and validated (pure)."""
import json
from dataclasses import dataclass

from omi_lint.shared.domain.config import ConfigError

_ALLOWED = ("tests", "comments", "proof")


@dataclass(frozen=True)
class LintTask:
    repo: str
    base: str
    files: tuple[str, ...]
    auto_files: tuple[str, ...]
    allow: frozenset[str]
    excused: frozenset[str]
    test_commands: tuple[tuple[str, str], ...]
    report: str


def _value(data: dict, key: str):
    if key not in data:
        raise ConfigError(f"lint.json: '{key}' is missing")
    return data[key]


def _text(data: dict, key: str) -> str:
    value = _value(data, key)
    if not isinstance(value, str):
        raise ConfigError(f"lint.json: '{key}' must be a string")
    return value


def _texts(data: dict, key: str) -> list[str]:
    value = _value(data, key)
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise ConfigError(f"lint.json: '{key}' must be a list of strings")
    return value


def _commands(data: dict) -> tuple[tuple[str, str], ...]:
    value = _value(data, "test_commands")
    if not isinstance(value, list) or not all(
            isinstance(v, dict) and isinstance(v.get("app"), str) and isinstance(v.get("command"), str)
            for v in value):
        raise ConfigError("lint.json: 'test_commands' must be a list of {\"app\": text, \"command\": text}")
    return tuple((v["app"], v["command"]) for v in value)


def parse_task(text: str) -> LintTask:
    try:
        data = json.loads(text)
    except ValueError as error:
        raise ConfigError(f"lint.json: invalid JSON: {error}") from error
    if not isinstance(data, dict):
        raise ConfigError("lint.json: must be an object")
    allow = frozenset(_texts(data, "allow"))
    if not allow <= set(_ALLOWED):
        raise ConfigError(f"lint.json: 'allow' holds only {', '.join(_ALLOWED)}")
    return LintTask(repo=_text(data, "repo"), base=_text(data, "base"), files=tuple(_texts(data, "files")),
                    auto_files=tuple(_texts(data, "auto_files")), allow=allow,
                    excused=frozenset(_texts(data, "excused")), test_commands=_commands(data),
                    report=_text(data, "report"))
