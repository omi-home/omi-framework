"""What the gate reads in the JSON of `omi-lint.py check --task` (pure)."""


def line(v: dict) -> str:
    """One violation as omi-lint prints it."""
    where = v["path"] if v["line"] is None else f"{v['path']}:{v['line']}"
    return f"{where}: [{v['rule']}] {v['problem']} → {v['fix']}"


def blocking(result: dict) -> list[dict]:
    """The violations that refuse the change: its own always, the tree's new ones only in mode `block`."""
    return result["change"] + (result["new"] if result["mode"] == "block" else [])


def gate_text(violations: list[dict]) -> str:
    return "\n".join(["The gate refused the change:", *(f"- {line(v)}" for v in violations), "Fix them and commit."])
