"""What the gate reads in the JSON of `omi-lint.py check --task` (pure)."""
import re


def line(v: dict) -> str:
    """One violation as omi-lint prints it."""
    where = v["path"] if v["line"] is None else f"{v['path']}:{v['line']}"
    return f"{where}: [{v['rule']}] {v['problem']} → {v['fix']}"


def blocking(result: dict) -> list[dict]:
    """The violations that refuse the change: its own always, the tree's new ones only in mode `block`."""
    return result["change"] + (result["new"] if result["mode"] == "block" else [])


def names_path(ruling: str, path: str) -> bool:
    """True when `ruling` names `path` whole, not as a part of a longer path."""
    return re.search(rf"(?<![\w./-]){re.escape(path)}(?![\w/-])", ruling) is not None


def returnable(result: dict, rulings: list[str]) -> list[dict]:
    """The violations the engineer can fix before the gate. The others are for main: a test no gate command
    collects, and a file outside Files that one of the report's `rulings` explains."""
    return [v for v in blocking(result) if v["rule"] != "uncollected-test"
            and not (v["rule"] == "scope" and any(names_path(r, v["path"]) for r in rulings))]


def gate_text(violations: list[dict]) -> str:
    return "\n".join(["The gate refused the change:", *(f"- {line(v)}" for v in violations), "Fix them and commit."])
