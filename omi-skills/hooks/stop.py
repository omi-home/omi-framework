"""Stop hook: run omi-check; block the turn once per distinct set of new violations."""
import hashlib

from _common import emit, project_root, read_payload
from omi_skills.shared.adapters import state_store as store
from omi_skills.entry.check_cli import run_check
from omi_skills.shared.domain.config import ConfigError
from omi_skills.shared.adapters.settings_file import state_dir


def main() -> None:
    root = project_root(read_payload())
    try:
        result = run_check(root)
    except ConfigError as e:
        emit({"systemMessage": f"omi-skills: {e}"})
        return
    if result is None:
        return
    guard = state_dir(root) / "stop-guard"
    n = len(result.new)
    if not n:
        guard.unlink(missing_ok=True)
        return
    if result.mode == "warn":
        emit({"systemMessage": f"omi-check: {n} warning(s)"})
        return
    fingerprint = hashlib.sha1("\n".join(sorted(v.key for v in result.new)).encode()).hexdigest()
    if guard.is_file() and guard.read_text(encoding="utf-8").strip() == fingerprint:
        emit({"systemMessage": f"omi-check: {n} violation(s) still open, not blocking again"})
        return
    store.ensure_state_dir(root)
    guard.write_text(fingerprint, encoding="utf-8")
    lines = "\n".join(v.format() for v in result.new)
    emit({"decision": "block", "reason": (
        f"omi-check found {n} new violation(s). Fix them before finishing, or ask the user whether to "
        f"accept them into the baseline (omi-check --write-baseline):\n{lines}")})


if __name__ == "__main__":
    main()
