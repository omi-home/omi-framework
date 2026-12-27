"""Run the lint commands a change calls for: each one that fails is a violation."""
from omi_lint.change.ports import Shell
from omi_lint.shared.domain.config import App
from omi_lint.shared.domain.violation import Violation


def run_linters(commands: list[tuple[App, str]], shell: Shell) -> list[Violation]:
    found = []
    for app, command in commands:
        code = shell.run(command, app.path)
        if code != 0:
            found.append(Violation("linters", app.path, None, f"`{command}` exited {code}",
                                   f"run it in {app.path} and fix what it reports"))
    return found
