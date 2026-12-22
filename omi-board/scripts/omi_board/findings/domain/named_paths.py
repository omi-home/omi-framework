import re

_PATH = re.compile(r"(?<![\w/.:-])((?:[\w.-]+/)+[\w.-]+\.\w+)")


def named_paths(text: str) -> list[str]:
    """Repo-relative paths named in a finding's text: at least one `/` and an extension; URLs are not paths."""
    text = re.sub(r"\w+://\S+", "", text)
    return _PATH.findall(text)
