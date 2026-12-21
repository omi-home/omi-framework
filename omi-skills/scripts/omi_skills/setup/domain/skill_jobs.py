"""Match a skill's name and description against the jobs omi-skills already does."""
import re

# omi job → words that show another skill does the same job (matched on name + description).
JOBS = {
    "brainstorm": r"brainstorm|design doc|clarify (?:intent|requirements)",
    "plan": r"implementation plans?|writing plans?|plan before (?:coding|code)",
    "execute": r"executing plans?|test[- ]driven|\btdd\b|red[- ]green",
    "debug": r"debug|root cause",
    "lean": r"yagni|minimal (?:code|change)|over-?engineer|simplif",
    "review": r"code review|review (?:a |the )?(?:change|diff|pr|pull request)",
    "review-feedback": r"review feedback|receiving (?:code )?review",
    "audit": r"\baudit\b|tech(?:nical)? debt",
    "ui-design": r"\bui\b|\bux\b|frontend design|design system",
    "e2e": r"playwright|browser (?:test|automation)|end[- ]to[- ]end",
    "commit": r"commit message",
    "brief": r"terse|concise (?:replies|answers|mode)|fewer tokens|token[- ]sav",
    "database": r"database schema|schema design|\bmigrations?\b|entity.relationship|\bpgschema\b",
    "backend": r"\bbackend\b|api endpoints?|rest api|golang|fastapi|django|flask|asp\.net",
}
JOB_PATTERNS = {job: re.compile(p, re.I) for job, p in JOBS.items()}
OMI_PLUGIN = re.compile(r"^omi-skills@")
NOT_FOR = re.compile(r"\bnot for\b", re.I)


def _frontmatter(text: str) -> dict:
    m = re.match(r"---\s*\n(.*?)\n---", text, re.S)
    if not m:
        return {}
    meta, key = {}, None
    for line in m.group(1).splitlines():
        kv = re.match(r"^([A-Za-z0-9_-]+):\s*(.*)$", line)
        if kv:
            key, value = kv.group(1), kv.group(2).strip()
            meta[key] = "" if value in (">", "|", ">-", "|-") else value.strip("\"'")
        elif key and line.strip():
            meta[key] = (meta[key] + " " + line.strip()).strip()
    return meta


def _dict(value) -> dict:
    return value if isinstance(value, dict) else {}


def _list(value) -> list:
    return value if isinstance(value, list) else []
