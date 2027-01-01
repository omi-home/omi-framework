"""What the gate reads in the JSON of `omi-lint.py check --task` (pure)."""
import re


def line(v: dict) -> str:
    """One violation as omi-lint prints it."""
    where = v["path"] if v["line"] is None else f"{v['path']}:{v['line']}"
    return f"{where}: [{v['rule']}] {v['problem']} → {v['fix']}"


def blocking(result: dict) -> list[dict]:
    """The violations that refuse the change: its own always, the tree's new ones only in mode `block`."""
    return result["change"] + (result["new"] if result["mode"] == "block" else [])


def unproven(result: dict) -> list[str]:
    """New branches omi-lint found without a `Proof:` line, as lines; empty in an older result without the key."""
    return [line(v) for v in result.get("unproven", [])]


def names_path(ruling: str, path: str) -> bool:
    """True when `ruling` names `path` whole, not as a part of a longer path."""
    return re.search(rf"(?<![\w./-]){re.escape(path)}(?![\w/-])", ruling) is not None


def returnable(result: dict, rulings: list[str]) -> list[dict]:
    """The violations the engineer can fix before the gate. The others are for main: a test no gate command
    collects, and a file outside Files omi-lint calls ruled (or, before `ruled`, a `Ruling:` line explains)."""
    has_ruled = "ruled" in result
    ruled_paths = {v["path"] for v in result.get("ruled", []) if v["rule"] == "scope"}
    return [v for v in blocking(result) if v["rule"] != "uncollected-test"
            and not (v["rule"] == "scope" and (
                v["path"] in ruled_paths if has_ruled
                else any(names_path(r, v["path"]) for r in rulings)))]


def ruled_comments(result: dict) -> list[str]:
    """The lost comments a `Ruling: comment` line of the report excused, as lines; none from an omi-lint
    before `ruled`. An excused file outside Files is not one: it stays in `change` for main."""
    return [line(v) for v in result.get("ruled", []) if v["rule"] == "lost-comments"]


def removed_comment_lines(lines: list[str]) -> list[str]:
    """The review request's list of comments the engineer removed with a reason; empty when there are none."""
    if not lines:
        return []
    return ["Comments the engineer removed with a reason (a comment that was still true is a `risk`):",
            *(f"- {text}" for text in lines)]


def gate_text(violations: list[dict]) -> str:
    return "\n".join(["The gate refused the change:", *(f"- {line(v)}" for v in violations), "Fix them and commit."])


def linter_output(result: dict) -> list[str]:
    """What the refusing linters said last; empty when no linter refused."""
    if "linter_output" not in result:
        return []
    return ["Last lines of the linters:", "```", result["linter_output"], "```"]


def untested_lines(places: list[dict]) -> list[str]:
    """The reviewer's report of added lines no test runs, at most 30 places; empty when there are none."""
    if not places:
        return []
    more = [f"- and {len(places) - 30} more, see summary.md"] if len(places) > 30 else []
    return ["Added lines no test the gate ran covers (a report, not a refusal; a missing test for a branch "
            "that matters is a `risk`):", *(f"- {v['path']}: {v['problem']}" for v in places[:30]), *more]


def review_lines(groups: dict | None) -> list[str]:
    """What the reviewer need not look for again, and which rule groups are off, from the run state's
    `lint_groups`; empty when there is nothing to say."""
    if groups is None:
        return []
    lines = []
    if groups["clean"]:
        lines += ["omi-lint ran these rules on this diff without a violation; do not look for them again:",
                  *(f"- {g['group']}: {g['checks']}" for g in groups["clean"])]
    yours = [name for name in groups["off"] if name != "linters"]   # a reviewer cannot run a linter
    if yours:
        lines += ["These groups are off, so they are yours to check:", *(f"- {name}" for name in yours)]
    if "linters" in groups["off"]:
        lines.append("omi-lint ran no linter (the settings name none for the changed apps); "
                     "a linter inside a test command shows in the gate logs.")
    return lines
