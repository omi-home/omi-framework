"""The command that resumes a fix round from its message file (pure)."""
import re


def resume_round(key: str, round_file: str | None) -> str:
    """`fix` with the round's own message (a numbered fix, gate-failure or conflict file), else `gate`, which
    recovers the work and resumes the engineer."""
    if round_file and re.fullmatch(r"(fix|gate-fail|conflict)-\d+\.md", round_file):
        return f"omi_squad.py fix {key} .omi/squad/runs/{key}/{round_file}"
    return f"omi_squad.py gate {key}"
