"""Read an implementation plan (the omi-skills `plan` format) and import it as one feature item plus one task item
per `### Task <n>:` section. Idempotent: an item is identified by (plan path, task number), and a re-import
changes only what the plan owns (title, body, risk, level, repo, parent, files, plan dependencies, plan links, the
`ui` label, and the feature's kind), never status, stage or assignee. The optional header lines `**Type:**`
(feature kind), `**Epic:**` (the feature's parent) and `**Milestone:**` (feature and tasks) are owned by the plan
only when present: without them, parent and milestone stay as they are.
"""
import json
import re
import subprocess
from pathlib import Path

from . import documents
from .entry.wiring import items_ports
from .items.domain.catalog import LEVELS, RISKS
from .items.use_cases import add_item, dependencies, labels, links, set_fields, set_files, show_item
from .shared.adapters.sqlite.connection import update_row
from .shared.adapters.workspace_root import id_prefix
from .shared.domain.errors import BoardError

items = type("ItemsFacade", (), {
    "RISKS": RISKS, "LEVELS": LEVELS,
    "add_item": staticmethod(lambda conn, *a, **kw: add_item.add_item(items_ports(conn), *a, **kw)),
    "get_item": staticmethod(lambda conn, key: show_item.get_item(items_ports(conn), key)),
    "set_fields": staticmethod(lambda conn, key, actor, **kw: set_fields.set_fields(items_ports(conn), key, actor, **kw)),
    "set_files": staticmethod(lambda conn, key, files, actor: set_files.set_files(items_ports(conn), key, files, actor)),
    "add_link": staticmethod(lambda conn, key, kind, target, actor: links.add_link(items_ports(conn), key, kind, target, actor)),
    "remove_link": staticmethod(lambda conn, key, kind, target, actor: links.remove_link(items_ports(conn), key, kind, target, actor)),
    "add_dependency": staticmethod(lambda conn, key, other, actor: dependencies.add_dependency(items_ports(conn), key, other, actor)),
    "remove_dependency": staticmethod(lambda conn, key, other, actor: dependencies.remove_dependency(items_ports(conn), key, other, actor)),
    "add_label": staticmethod(lambda conn, key, label, actor: labels.add_label(items_ports(conn), key, label, actor)),
    "remove_label": staticmethod(lambda conn, key, label, actor: labels.remove_label(items_ports(conn), key, label, actor)),
    "log_event": staticmethod(lambda conn, iid, actor, field, old, new: items_ports(conn).items.log_event(iid, actor, field, old, new)),
})
_TITLE = re.compile(r"^# (.+?)(?:\s+(?:Implementation\s+)?Plan)?\s*$")
_TASK = re.compile(r"^### Task (\d+):\s*(.+?)\s*$")
_HEADING = re.compile(r"^#{1,3} ")
_FILES_BULLET = re.compile(r"^[-*]\s+(Create|Modify|Test|Unaffected):\s*(.*)$")
_DEPENDS = re.compile(r"\*\*Depends:\*\*\s*([^·]*)")
_RISK = re.compile(r"\*\*Risk:\*\*\s*(\S+)")
_LEVEL = re.compile(r"\*\*Level:\*\*\s*(\S+)(\s*\([^)]+\))?")
_DESIGN = re.compile(r"\*\*Design:\*\*\s*`([^`]+)`")
_TASK_REF = re.compile(r"Task\s+(\d+)(?:\s*[–-]\s*(?:Task\s+)?(\d+))?")
_LINE_SUFFIX = re.compile(r":[0-9][0-9,\-–]*$")
_BACKTICK = re.compile(r"`([^`]+)`")
PLAN_LINK_KINDS = ("plan", "spec", "design")
PLAN_KINDS = ("feature", "nfr", "change")
_HEADER = {"**Goal:**": "goal", "**Spec:**": "spec", "**Type:**": "type", "**Epic:**": "epic", "**Milestone:**": "milestone"}


def _unfenced(lines):
    """Yield (line, inside_fence) so examples in ``` blocks are never read as plan metadata."""
    fenced = False
    for line in lines:
        if line.lstrip().startswith("```"):
            fenced = not fenced
            yield line, True
        else:
            yield line, fenced


def _paths(rest: str) -> list[str]:
    """Backticked paths of a Files bullet up to its first sentence end, skipping text inside (...) and spans with
    spaces, and dropping a `:12,40` line suffix."""
    out, depth, i = [], 0, 0
    while i < len(rest):
        ch = rest[i]
        if ch == "`":
            end = rest.find("`", i + 1)
            if end < 0:
                break
            span = rest[i + 1:end].strip()
            if depth == 0 and span and " " not in span:
                out.append(_LINE_SUFFIX.sub("", span))
            i = end + 1
            continue
        if ch == "(":
            depth += 1
        elif ch == ")" and depth:
            depth -= 1
        elif ch == "." and depth == 0 and rest[i + 1:i + 2] in ("", " ", "\t"):
            break   # the path list ended; what follows is prose, whose `code` is not a file
        i += 1
    return out


def _depends(text: str) -> list[int]:
    found = set()
    for start, end in _TASK_REF.findall(text):
        found.update(range(int(start), int(end or start) + 1))
    return sorted(found)


def _parse_task(number: int, title: str, lines: list[str], plan_name: str = "plan") -> dict:
    task = {"number": number, "title": title, "body": "\n".join(lines).strip(), "files": [], "unaffected": [], "depends": [],
            "risk": None, "level": None, "design": None}
    seen, in_files, got_depends, reason = set(), False, False, ""
    for line, fenced in _unfenced(lines):
        if fenced:
            in_files = False
            continue
        stripped = line.strip()
        if stripped.startswith("**Files:**"):
            in_files = True
            continue
        bullet = _FILES_BULLET.match(stripped)
        if in_files and not bullet and re.match(r"[-*]\s", stripped) and not line[:1].isspace():
            raise BoardError(f"{plan_name}: Task {number}: Files line not understood: '{stripped}'"
                             " (use - Create:, - Modify:, - Test: or - Unaffected:)")
        if in_files and line[:1].isspace() and not bullet:
            continue   # an indented continuation of a bullet
        if in_files and bullet and bullet.group(1) == "Unaffected":
            if not re.search(r"\([^)]+\)", bullet.group(2)):
                raise BoardError(f"{plan_name}: Task {number}: Unaffected needs a reason in (...)")
            task["unaffected"].extend(p for p in _paths(bullet.group(2)) if p not in task["unaffected"])
            continue
        if in_files and bullet:
            for path in _paths(bullet.group(2)):
                if path not in seen:
                    seen.add(path)
                    task["files"].append((bullet.group(1).lower(), path))
            continue
        in_files = False
        if not got_depends and (m := _DEPENDS.search(line)):
            task["depends"], got_depends = _depends(m.group(1)), True
        if task["risk"] is None and (m := _RISK.search(line)):
            risk = m.group(1).strip("*`.,").lower()
            if risk not in items.RISKS:
                raise BoardError(f"Task {number}: risk '{risk}' must be low, medium or high")
            task["risk"] = risk
        if task["level"] is None and (m := _LEVEL.search(line)):
            level = m.group(1).strip("*`.,").lower()
            if level not in items.LEVELS:
                raise BoardError(f"Task {number}: level '{level}' must be low, medium or high")
            task["level"] = level
            reason = (m.group(2) or "").strip()
        if task["design"] is None and (m := _DESIGN.search(line)):
            task["design"] = m.group(1)
    if task["level"] and task["risk"] and items.LEVELS.index(task["level"]) < items.RISKS.index(task["risk"]):
        if not reason:
            raise BoardError(f"{plan_name}: Task {number}: Level {task['level']} is below Risk {task['risk']}:"
                             f" raise it or give the reason, e.g. **Level:** {task['level']} (cherry-pick only)")
    return task


def parse_plan(text: str, name: str = "plan") -> dict:
    plan = {"title": None, "tasks": [], **{field: None for field in _HEADER.values()}}
    current = None   # (number, title, lines) of the task being read
    for line, fenced in _unfenced(text.lstrip("\ufeff").splitlines()):
        if not fenced and _HEADING.match(line):
            if current:
                plan["tasks"].append(_parse_task(*current, name))
                current = None
            if m := _TASK.match(line):
                current = (int(m.group(1)), m.group(2), [])
            elif plan["title"] is None and (m := _TITLE.match(line)):
                plan["title"] = m.group(1)
            continue
        if current:
            current[2].append(line)
            continue
        for label, field in _HEADER.items():
            if not fenced and line.startswith(label) and plan[field] is None:
                plan[field] = line[len(label):].strip()
    if current:
        plan["tasks"].append(_parse_task(*current, name))
    return plan


# ---- import -----------------------------------------------------------------------------------------------

def _relative(root: Path, plan_path: Path) -> str:
    try:
        return plan_path.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return plan_path.resolve().as_posix()


_KEEP = object()   # a field the plan does not set: left as it is


def _upsert(conn, prefix, plan_rel, number, kind, title, body, risk, level, repo, parent, milestone,
            actor, fill_repo=False) -> tuple[str, bool, bool]:
    """(key, created, changed) for the item (plan_rel, number). parent/milestone may be _KEEP."""
    row = conn.execute("SELECT key, kind, repo_path AS repo FROM items WHERE plan_path=? AND plan_task_number=?",
                       (plan_rel, number)).fetchone()
    fields = {"title": title, "body": body, "risk": risk, "level": level}
    if parent is not _KEEP:
        fields["parent"] = parent
    if milestone is not _KEEP:
        fields["milestone"] = milestone
    if repo is not None and not (fill_repo and row and row["repo"]):   # fill_repo: keep a repo the item has
        fields["repo"] = repo
    if row is None:
        key = items.add_item(conn, prefix, kind, title, body=body, risk=risk, level=level, repo=repo,
                             parent=fields.get("parent"), actor=actor)
        item_id = items.get_item(conn, key)["id"]
        update_row(conn, "items", item_id, plan_path=plan_rel, plan_task_number=number)
        if fields.get("milestone"):
            items.set_fields(conn, key, actor, milestone=fields["milestone"])
        return key, True, False
    changed = False
    if row["kind"] != kind:
        item_id = items.get_item(conn, row["key"])["id"]
        update_row(conn, "items", item_id, kind=kind)
        items.log_event(conn, item_id, actor, "kind", row["kind"], kind)
        changed = True
    return row["key"], False, bool(items.set_fields(conn, row["key"], actor, **fields)) or changed


def _sync_files(conn, key, files, actor) -> bool:
    return items.set_files(conn, key, files, actor)


def _sync_links(conn, key, wanted: set, actor) -> bool:
    item_id = items.get_item(conn, key)["id"]
    current = {(r["kind"], r["target"]) for r in conn.execute(
        f"SELECT kind, target FROM item_links WHERE item_id=? AND kind IN ({','.join('?' * len(PLAN_LINK_KINDS))})",
        (item_id, *PLAN_LINK_KINDS))}
    changed = False
    for kind, target in sorted(current - wanted):
        changed |= items.remove_link(conn, key, kind, target, actor)
    for kind, target in sorted(wanted - current):
        changed |= items.add_link(conn, key, kind, target, actor)
    return changed


def _sync_dependencies(conn, plan_rel: str, task_keys: dict[int, str], wanted: dict[int, set[int]], actor) -> set[str]:
    """Make dependencies between this plan's tasks equal `wanted`. A dependency on a task the plan no longer has is
    dropped too (else it would block forever); dependencies to items outside the plan stay."""
    owned = {r["id"]: (r["plan_task_number"], r["key"]) for r in conn.execute(
        "SELECT id, plan_task_number, key FROM items WHERE plan_path=? AND plan_task_number > 0", (plan_rel,))}
    key_of = {number: key for number, key in owned.values()}
    current = {number: set() for number in task_keys}
    marks = ",".join("?" * len(owned))
    for item_id, on_id in conn.execute(f"SELECT item_id, depends_on_item_id FROM item_dependencies"
                                       f" WHERE item_id IN ({marks}) AND depends_on_item_id IN ({marks})",
                                       (*owned, *owned)):
        number = owned[item_id][0]
        if number in current:
            current[number].add(owned[on_id][0])
    changed = set()
    for number, key in task_keys.items():
        for on in sorted(current[number] - wanted[number]):
            items.remove_dependency(conn, key, key_of[on], actor); changed.add(key)
    for number, key in task_keys.items():
        for on in sorted(wanted[number] - current[number]):
            items.add_dependency(conn, key, task_keys[on], actor); changed.add(key)
    return changed


def _refuse_renumbering(conn, plan_rel: str, tasks: list[dict]) -> None:
    """Items are identified by task number, so a renumbered plan would hand one item's status (maybe `done`) to
    another task's work. Sign of it: a task's new title is the stored title of another task of this plan."""
    stored = {r["plan_task_number"]: r for r in conn.execute(
        "SELECT plan_task_number, key, title, status FROM items WHERE plan_path=? AND plan_task_number > 0", (plan_rel,))}
    by_title = {r["title"]: r for r in stored.values()}
    for task in tasks:
        own, other = stored.get(task["number"]), by_title.get(task["title"])
        if own and other and own["title"] != task["title"] and other["plan_task_number"] != task["number"]:
            raise BoardError(
                f"Task {task['number']} '{task['title']}' has the title of {other['key']} (Task {other['plan_task_number']}),"
                f" but Task {task['number']} is {own['key']} ({own['status']}, '{own['title']}'): were tasks renumbered?"
                " Keep each task's number; drop a task by deleting its section")


def _header_values(conn, plan: dict) -> tuple[str, object, object]:
    """(feature kind, epic key or _KEEP, milestone name or _KEEP), checked before anything is written."""
    kind = (plan["type"] or "feature").strip("`*. ").lower()
    if kind not in PLAN_KINDS:
        raise BoardError(f"**Type:** '{kind}' must be one of {'|'.join(PLAN_KINDS)}")
    epic = milestone = _KEEP
    if plan["epic"]:
        epic = plan["epic"].strip("`*. ")
        row = items.get_item(conn, epic)
        if row["kind"] != "epic":
            raise BoardError(f"**Epic:** {epic} is a {row['kind']}, not an epic")
    if plan["milestone"]:
        milestone = plan["milestone"].strip("`*. ")
        if not conn.execute("SELECT 1 FROM milestones WHERE project_id=1 AND name=?", (milestone,)).fetchone():
            raise BoardError(f"**Milestone:** {milestone} does not exist; create it first with `milestone add {milestone}`")
    return kind, epic, milestone


def _document_paths(root: Path, plan_rel: str, spec: str | None, tasks: list[dict]) -> list[str]:
    """Plan, its spec when the file exists, and each distinct design folder (docs/design/<feature>) of the tasks;
    a plan outside docs/plans (imported from elsewhere) records no documents at all."""
    try:
        documents._kind(documents._norm(plan_rel))
    except BoardError:
        return []
    wanted = [plan_rel]
    if spec and (root / spec).is_file():
        wanted.append(spec)
    for task in tasks:
        if task["design"]:
            wanted.append("/".join(task["design"].split("/")[:3]))
    out = []
    for rel in wanted:
        try:
            documents._kind(documents._norm(rel))
        except BoardError:
            continue
        if rel not in out:
            out.append(rel)
    return out


def workspace_repos(root: Path) -> list[str]:
    """Git repos (POSIX path relative to root) of the `skills.apps[].path` entries of .omi/omi-setting.json, once each."""
    try:
        setting = json.loads((root / ".omi" / "omi-setting.json").read_text(encoding="utf-8"))
        apps = setting["skills"]["apps"]
    except (OSError, ValueError, KeyError, TypeError):
        return []
    repos, base = [], root.resolve()
    for app in apps if isinstance(apps, list) else []:
        if not isinstance(app, dict) or not isinstance(app.get("path"), str):
            continue
        done = subprocess.run(["git", "-C", str(base / app["path"]), "rev-parse", "--show-toplevel"],
                              capture_output=True, text=True)
        top = Path(done.stdout.strip()).resolve() if done.returncode == 0 else None
        if top and base in top.parents and top.relative_to(base).as_posix() not in repos:
            repos.append(top.relative_to(base).as_posix())
    return repos


def _choose_repo(conn, root: Path, plan_rel: str, repo: str | None) -> tuple[str | None, bool]:
    """(repo, inferred). An explicit repo wins; else the feature's own; else the workspace's only repo."""
    if repo is not None:
        return repo, False
    row = conn.execute("SELECT repo_path AS repo FROM items WHERE plan_path=? AND plan_task_number=0", (plan_rel,)).fetchone()
    if row and row["repo"]:
        return row["repo"], True
    repos = workspace_repos(root)
    if len(repos) == 1:
        return repos[0], True
    raise BoardError(f"import-plan: no repo for {plan_rel}; pass --repo (one of: {', '.join(repos)})")


def import_plan(conn, root: Path, plan_path: Path, *, repo: str | None, actor: str) -> dict:
    root, plan_path = Path(root), Path(plan_path)
    try:
        text = plan_path.read_text(encoding="utf-8")
    except OSError as exc:
        raise BoardError(f"cannot read plan {plan_path}: {exc.strerror}") from None
    plan_rel = _relative(root, plan_path)
    plan = parse_plan(text, plan_rel)
    if not plan["tasks"]:
        raise BoardError(f"{plan_path}: no '### Task <n>: <title>' sections")
    numbers = [t["number"] for t in plan["tasks"]]
    if len(set(numbers)) != len(numbers):
        raise BoardError(f"{plan_path}: task numbers repeat")
    for task in plan["tasks"]:
        for on in task["depends"]:
            if on not in numbers or on == task["number"]:
                raise BoardError(f"Task {task['number']} depends on Task {on}, which the plan does not have")

    prefix = id_prefix(root)
    _refuse_renumbering(conn, plan_rel, plan["tasks"])
    repo, inferred = _choose_repo(conn, root, plan_rel, repo)
    spec = None
    if plan["spec"]:
        m = _BACKTICK.search(plan["spec"])
        spec = m.group(1) if m else plan["spec"]
    result, changed = {"feature": None, "created": [], "updated": [], "missing": [], "documents": None}, set()

    def record(key, created, did_change):
        if created:
            result["created"].append(key)
        elif did_change:
            changed.add(key)

    kind, epic, milestone = _header_values(conn, plan)
    feature, created, did = _upsert(conn, prefix, plan_rel, 0, kind, plan["title"] or plan_path.stem,
                                    plan["goal"] or "", None, None, repo, epic, milestone, actor)
    base_links = {("plan", plan_rel)} | ({("spec", spec)} if spec else set())
    record(feature, created, did | _sync_links(conn, feature, base_links, actor))
    result["feature"] = feature
    result["repo"], result["tasks"] = repo, plan["tasks"]   # for the caller's files check; it removes them

    task_keys, wanted = {}, {}
    for task in plan["tasks"]:
        key, created, did = _upsert(conn, prefix, plan_rel, task["number"], "task", task["title"], task["body"],
                                    task["risk"], task["level"], repo, feature, milestone, actor,
                                    fill_repo=inferred)
        did |= _sync_files(conn, key, task["files"], actor)
        did |= _sync_links(conn, key, base_links | ({("design", task["design"])} if task["design"] else set()), actor)
        did |= (items.add_label if task["design"] else items.remove_label)(conn, key, "ui", actor)
        record(key, created, did)
        task_keys[task["number"]] = key
        paths = {p for _, p in task["files"]}
        wanted[task["number"]] = set(task["depends"]) | {
            earlier["number"] for earlier in plan["tasks"]
            if earlier["number"] < task["number"] and paths & {p for _, p in earlier["files"]}}
    changed |= _sync_dependencies(conn, plan_rel, task_keys, wanted, actor) - set(result["created"])

    result["updated"] = sorted(changed, key=lambda k: int(k.rsplit("-", 1)[1]))
    result["missing"] = [r[0] for r in conn.execute(
        "SELECT plan_task_number FROM items WHERE plan_path=? AND plan_task_number > 0 ORDER BY plan_task_number",
        (plan_rel,)) if r[0] not in numbers]
    doc_paths = _document_paths(root, plan_rel, spec, plan["tasks"])
    result["documents"] = (documents.sync(conn, root, doc_paths, actor) if doc_paths
                           else {"added": [], "versioned": [], "missing": []})   # a plan outside docs/ has none
    return result
