"""Import an implementation plan as one feature item plus one task item per `### Task <n>:` section. Idempotent: an
item is identified by (plan path, task number), and a re-import changes only what the plan owns (title, body, risk,
level, repo, parent, files, plan dependencies, plan links, plan feedback fixes, the `ui` label, and the feature's kind),
never status, stage or assignee of an existing item. New tasks come in without a stage, even when the plan already
started: main runs `init` again, which checks them against develop and marks them ready.
`### Task <n>.<m>:` becomes a child of Task n's item, which is then a group whose status and stage follow its sub-tasks.
The optional header lines `**Type:**` (feature kind), `**Epic:**` (the feature's parent) and
`**Milestone:**` (feature and tasks) are owned by the plan only when present: without them, parent and milestone
stay as they are.
"""
import re
from pathlib import PurePath

from ...documents.domain.doc_paths import kind_of, norm
from ...shared.domain.errors import BoardError
from ...shared.domain.task_number import group_of, order
from ..domain.plan_parser import PLAN_KINDS, parse_plan
from ..ports import Ports

_BACKTICK = re.compile(r"`([^`]+)`")
_FEEDBACK_KEY = re.compile(r"FB-\d+")
_KEEP = object()   # a field the plan does not set: left as it is


def _upsert(p: Ports, prefix, plan_rel, number, kind, title, body, risk, level, repo, parent, milestone,
            actor, fill_repo=False) -> tuple[str, bool, bool]:
    """(key, created, changed) for the item (plan_rel, number). parent/milestone may be _KEEP."""
    row = p.plans.task_item(plan_rel, number)
    fields = {"title": title, "body": body, "risk": risk, "level": level}
    if parent is not _KEEP:
        fields["parent"] = parent
    if milestone is not _KEEP:
        fields["milestone"] = milestone
    if repo is not None and not (fill_repo and row and row["repo"]):   # fill_repo: keep a repo the item has
        fields["repo"] = repo
    if row is None:
        item_repo = None if fill_repo and group_of(number) is not None else repo
        key = p.items.add_item(prefix, kind, title, body=body, risk=risk, level=level, repo=item_repo,
                               parent=fields.get("parent"), actor=actor)
        item_id = p.items.get_item(key)["id"]
        p.plans.mark_plan_task(item_id, plan_rel, number)
        if fields.get("milestone"):
            p.items.set_fields(key, actor, milestone=fields["milestone"])
        return key, True, False
    changed = False
    if row["kind"] != kind:
        item_id = p.items.get_item(row["key"])["id"]
        p.plans.set_kind(item_id, kind)
        p.items.log_event(item_id, actor, "kind", row["kind"], kind)
        changed = True
    return row["key"], False, bool(p.items.set_fields(row["key"], actor, **fields)) or changed


def _sync_links(p: Ports, key, wanted: set, actor) -> bool:
    current = p.plans.plan_links(p.items.get_item(key)["id"])
    changed = False
    for kind, target in sorted(current - wanted):
        changed |= p.items.remove_link(key, kind, target, actor)
    for kind, target in sorted(wanted - current):
        changed |= p.items.add_link(key, kind, target, actor)
    return changed


def _needs(task: dict, earlier: dict) -> bool:
    """Both tasks edit a file, or `task` has one that `earlier` creates: its gate runs that file, so it must exist."""
    paths, run_only = {path for _, path in task["files"]}, {*task["run_only"], *earlier["run_only"]}
    return any(path in paths and (action == "create" or path not in run_only) for action, path in earlier["files"])


def _sync_dependencies(p: Ports, plan_rel: str, task_keys: dict[int | str, str],
                       wanted: dict[int | str, set[int | str]], actor) -> set[str]:
    """Make dependencies between this plan's tasks equal `wanted`. A dependency on a task the plan no longer has is
    dropped too (else it would block forever); dependencies to items outside the plan stay."""
    owned = {r["id"]: (r["plan_task_number"], r["key"]) for r in p.plans.plan_tasks(plan_rel)}
    key_of = {number: key for number, key in owned.values()}
    current = {number: set() for number in task_keys}
    for item_id, on_id in p.plans.dependencies_among(list(owned)):
        number = owned[item_id][0]
        if number in current:
            current[number].add(owned[on_id][0])
    changed = set()
    for number, key in task_keys.items():
        for on in sorted(current[number] - wanted[number], key=order):
            p.items.remove_dependency(key, key_of[on], actor)
            changed.add(key)
    for number, key in task_keys.items():
        for on in sorted(wanted[number] - current[number], key=order):
            p.items.add_dependency(key, task_keys[on], actor)
            changed.add(key)
    return changed


def _refuse_renumbering(p: Ports, plan_rel: str, tasks: list[dict]) -> None:
    """Items are identified by task number, so a renumbered plan would hand one item's status (maybe `done`) to
    another task's work. Sign of it: a task's new title is the stored title of another task of this plan."""
    stored = {r["plan_task_number"]: r for r in p.plans.plan_tasks(plan_rel)}
    by_title = {r["title"]: r for r in stored.values()}
    for task in tasks:
        own, other = stored.get(task["number"]), by_title.get(task["title"])
        if own and other and own["title"] != task["title"] and other["plan_task_number"] != task["number"]:
            raise BoardError(
                f"Task {task['number']} '{task['title']}' has the title of {other['key']} (Task {other['plan_task_number']}),"
                f" but Task {task['number']} is {own['key']} ({own['status']}, '{own['title']}'): were tasks renumbered?"
                " Keep each task's number; drop a task by deleting its section")


def _validate_fixes(p: Ports, tasks: list[dict]) -> None:
    """Check every `**Fixes:**` word before anything is written."""
    for task in tasks:
        for word in task["fixes"]:
            if not _FEEDBACK_KEY.fullmatch(word):
                raise BoardError(f"Task {task['number']}: Fixes: '{word}' is not a feedback key")
            status = p.feedback.status_of(word)
            if status is None:
                raise BoardError(f"Task {task['number']}: Fixes: unknown feedback {word}")
            if status == "dismissed":
                same_as = p.feedback.same_as_of(word)
                if same_as:
                    raise BoardError(
                        f"Task {task['number']}: Fixes: {word} is dismissed: same as {same_as}, write {same_as} instead")
                raise BoardError(f"Task {task['number']}: Fixes: {word} is dismissed")


def _header_values(p: Ports, plan: dict) -> tuple[str, object, object]:
    """(feature kind, epic key or _KEEP, milestone name or _KEEP), checked before anything is written."""
    kind = (plan["type"] or "feature").strip("`*. ").lower()
    if kind not in PLAN_KINDS:
        raise BoardError(f"**Type:** '{kind}' must be one of {'|'.join(PLAN_KINDS)}")
    epic = milestone = _KEEP
    if plan["epic"]:
        epic = plan["epic"].strip("`*. ")
        row = p.items.get_item(epic)
        if row["kind"] != "epic":
            raise BoardError(f"**Epic:** {epic} is a {row['kind']}, not an epic")
    if plan["milestone"]:
        milestone = plan["milestone"].strip("`*. ")
        if not p.milestones.exists(milestone):
            raise BoardError(f"**Milestone:** {milestone} does not exist; create it first with `milestone add {milestone}`")
    return kind, epic, milestone


def _document_paths(p: Ports, plan_rel: str, spec: str | None, tasks: list[dict]) -> list[str]:
    """Plan, its spec when the file exists, and each distinct design folder (docs/design/<feature>) of the tasks;
    a plan outside docs/plans (imported from elsewhere) records no documents at all."""
    try:
        kind_of(norm(plan_rel))
    except BoardError:
        return []
    wanted = [plan_rel]
    if spec and p.files.is_file(spec):
        wanted.append(spec)
    for task in tasks:
        if task["design"]:
            wanted.append("/".join(task["design"].split("/")[:3]))
    out = []
    for rel in wanted:
        try:
            kind_of(norm(rel))
        except BoardError:
            continue
        if rel not in out:
            out.append(rel)
    return out


def _choose_repo(p: Ports, plan_rel: str, repo: str | None) -> tuple[str | None, bool]:
    """(repo, inferred). An explicit repo wins; else the feature's own; else the workspace's only repo."""
    if repo is not None:
        return repo, False
    row = p.plans.task_item(plan_rel, 0)
    if row and row["repo"]:
        return row["repo"], True
    repos = p.files.workspace_repos()
    if len(repos) == 1:
        return repos[0], True
    raise BoardError(f"import-plan: no repo for {plan_rel}; pass --repo (one of: {', '.join(repos)})")


def import_plan(p: Ports, plan_path, *, repo: str | None, actor: str) -> dict:
    text = p.files.read_plan(plan_path)
    plan_rel = p.files.relative(plan_path)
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
    _validate_fixes(p, plan["tasks"])

    prefix = p.files.id_prefix()
    _refuse_renumbering(p, plan_rel, plan["tasks"])
    repo, inferred = _choose_repo(p, plan_rel, repo)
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

    kind, epic, milestone = _header_values(p, plan)
    feature, created, did = _upsert(p, prefix, plan_rel, 0, kind, plan["title"] or PurePath(plan_path).stem,
                                    plan["goal"] or "", None, None, repo, epic, milestone, actor)
    base_links = {("plan", plan_rel)} | ({("spec", spec)} if spec else set())
    record(feature, created, did | _sync_links(p, feature, base_links, actor))
    result["feature"] = feature
    result["repo"], result["tasks"] = repo, plan["tasks"]   # for the caller's files check; it removes them

    task_keys, wanted = {}, {}
    for task in sorted(plan["tasks"], key=lambda t: order(t["number"])):
        group = group_of(task["number"])
        parent = task_keys[group] if group is not None else feature
        key, created, did = _upsert(p, prefix, plan_rel, task["number"], "task", task["title"], task["body"],
                                    task["risk"], task["level"], repo, parent, milestone, actor,
                                    fill_repo=inferred)
        did |= p.items.set_files(key, task["files"], actor, run_only=task["run_only"])
        did |= _sync_links(p, key, base_links | ({("design", task["design"])} if task["design"] else set()), actor)
        did |= (p.items.add_label if task["design"] else p.items.remove_label)(key, "ui", actor)
        did |= p.feedback.set_plan_fixes(key, task["fixes"])
        record(key, created, did)
        task_keys[task["number"]] = key
        wanted[task["number"]] = set(task["depends"]) | {
            earlier["number"] for earlier in plan["tasks"]
            if order(earlier["number"]) < order(task["number"]) and _needs(task, earlier)}
    changed |= _sync_dependencies(p, plan_rel, task_keys, wanted, actor) - set(result["created"])

    result["updated"] = sorted(changed, key=lambda k: int(k.rsplit("-", 1)[1]))
    result["missing"] = sorted((r["plan_task_number"] for r in p.plans.plan_tasks(plan_rel)
                                if r["plan_task_number"] not in numbers), key=order)
    doc_paths = _document_paths(p, plan_rel, spec, plan["tasks"])
    result["documents"] = (p.documents.sync(doc_paths, actor) if doc_paths
                           else {"added": [], "versioned": [], "missing": []})   # a plan outside docs/ has none
    return result
