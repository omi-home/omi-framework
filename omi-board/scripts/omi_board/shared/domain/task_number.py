"""A plan's task number: int 5 for Task 5, str '5.1' for Task 5.1 (pure)."""
import re

from .errors import BoardError

_PLAIN = re.compile(r"^(\d+)(?:\.(\d+))?$")
_DEEP = re.compile(r"^\d+(?:\.\d+){2,}$")


def parse(text: str) -> int | str:
    if _DEEP.fullmatch(text):
        raise BoardError(f"Task {text}: only one level of sub-tasks is allowed")
    m = _PLAIN.fullmatch(text)
    if m is None:
        raise BoardError(f"Task {text}: not a task number")
    task, sub = m.group(1), m.group(2)
    if sub is None:
        return int(task)
    if int(sub) == 0 or (len(sub) > 1 and sub.startswith("0")):
        raise BoardError(f"Task {text}: number sub-tasks 5.1, 5.2, and so on")
    return f"{int(task)}.{sub}"


def order(number: int | str) -> tuple[int, int]:
    if isinstance(number, int):
        return number, 0
    task, sub = number.split(".")
    return int(task), int(sub)


def join(task: int, sub: int) -> int | str:
    return task if sub == 0 else f"{task}.{sub}"


def group_of(number: int | str) -> int | None:
    return None if isinstance(number, int) else int(number.split(".", 1)[0])
