"""The next version from Conventional Commits: TYPE parses a subject, `_semver` a version text."""
import re

TYPE = re.compile(r"^(\w+)(\([^)]*\))?(!)?:\s*(.*)$")


def next_version(last_tag: str | None, subjects: list[str], bodies: list[str]) -> str:
    major, minor, patch = map(int, (last_tag or "v0.0.0").lstrip("v").split("."))
    parsed = [TYPE.match(s) for s in subjects]
    if any(m and m.group(3) for m in parsed) or any("BREAKING CHANGE" in b for b in bodies):
        return f"v{major + 1}.0.0"
    if any(m and m.group(1) == "feat" for m in parsed):
        return f"v{major}.{minor + 1}.0"
    return f"v{major}.{minor}.{patch + 1}"


def _semver(text: str | None) -> tuple[int, int, int]:
    try:
        major, minor, patch = (int(part) for part in str(text or "0.0.0").lstrip("v").split("."))
    except ValueError:
        return (0, 0, 0)
    return (major, minor, patch)
