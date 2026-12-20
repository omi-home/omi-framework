"""Where an orphaned stage resumes: the stages and the command, pure rules."""
ORPHAN_STAGES = ("running", "fixing", "gate", "review")


def resume_command(key: str, stage: str, fix_names: list[str]) -> str:
    """The command that resumes `key` stuck at `stage`; `fix_names` are its `fix-*.md` run files."""
    numbered = [(int(n[4:-3]), n) for n in fix_names if n[4:-3].isdigit()] if stage == "fixing" else []
    if numbered:
        return f"omi_squad.py fix {key} .omi/squad/runs/{key}/{max(numbered)[1]}"
    return f"omi_squad.py gate {key}"
