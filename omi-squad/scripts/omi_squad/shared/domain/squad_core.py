"""The verify line of a role's core.md copy inside an agent image.

Each role's copy of omi-skills' `core/core.md` gets the squad's text instead of the host's: the
engineer is told to run its own task's test files and leave the full suites to the gate, and every
other role loses the line (its own rules already say what it runs). Without the rewrite a container
agent would read the literal `{verify}` / `{check}` placeholders, or — under Claude Code, where the
SessionStart hook fills them — the project's full test suites.
"""
from .errors import ConfigError

ENGINEER_LINE = ("- **Verify before claiming done.** Run the test files of your own task and the omi-lint "
                 "command at the end of your task packet's `## Files` section, read the output, and only "
                 "then say done, fixed or passing. The squad's gate runs the full suites: do not run them.")


LINT_RESULT = "lint-result.json"   # omi-lint's answer on a finished engineer's run; the pipeline reads it once


def lint_command(key: str) -> str:
    """The check `ENGINEER_LINE` sends the engineer of task `key` to: the one the gate runs."""
    return f"python3 /opt/omi/omi-lint/scripts/omi-lint.py check --root /ws --task /runs/{key}/lint.json"


def lint_job(key: str) -> tuple[str, ...]:
    """The argv `agent_run` and the gate both pass to `jobs.job` for the `key` lint check."""
    return ("gate_job", "lint", "--root", "/ws", "--task", f"/runs/{key}/lint.json")


def squad_core(core: str, role: str) -> str:
    """`core` with its one `- **Verify before claiming done.**` line replaced (engineer) or removed
    (every other role). No such line, or more than one: ConfigError — the image build fails rather
    than shipping the wrong text."""
    lines = core.splitlines()
    found = [i for i, line in enumerate(lines) if line.startswith("- **Verify before claiming done.**")]
    if len(found) != 1:
        raise ConfigError(f"core/core.md: expected exactly one '- **Verify before claiming done.**' "
                          f"line, found {len(found)}")
    if role == "engineer":
        lines[found[0]] = ENGINEER_LINE
    else:
        del lines[found[0]]
    return "\n".join(lines) + ("\n" if core.endswith("\n") else "")
