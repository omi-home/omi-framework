"""Quality control before release: build written acceptance criteria, run the checked agent, gate the release."""
import re
import json
import subprocess
from pathlib import Path

from . import docker, hub, packet, release, runs
from .config import InfraError, SquadError
from .packet import plan_sections, runs_dir

# Stop is pipeline.Stop; imported lazily in run() to avoid a cycle (pipeline imports release imports quality).

ROLE = "quality-control-engineer"
LABEL = "quality-control"
RESULTS = ("PASS", "FAIL", "CANNOT_CHECK")


def _section(text: str, name: str) -> str:
    match = re.search(rf"^## {re.escape(name)}\s*$(.*?)(?=^## |^---\s*$|^### |\Z)", text, re.M | re.S)
    return match.group(1).strip() if match else ""


def _bullets(text: str) -> list[str]:
    return [match.group(1).strip() for match in re.finditer(r"^\s*[-*+]\s+(.+?)\s*$", text, re.M)]


def _feature_links(feature: dict, kind: str) -> list[str]:
    return [link["target"] for link in feature.get("links", []) if link["kind"] == kind]


def criteria_for(root: Path, feature: dict) -> list[dict]:
    """Extract criteria from a linked spec, falling back to the linked plan."""
    root = Path(root)
    entries: list[tuple[str, str]] = []
    for spec in _feature_links(feature, "spec"):
        path = root / spec
        if not path.is_file():
            continue
        text = path.read_text(encoding="utf-8")
        section = _section(text, "Acceptance criteria")
        if section:
            entries = [(value, f"{spec}:Acceptance criteria") for value in _bullets(section)]
            if entries:
                break
        if not entries:
            success = _section(text, "Success")
            goals = _section(text, "Goals")
            success_values = _bullets(success) if _bullets(success) else ([success] if success else [])
            entries = ([(value, f"{spec}:Success") for value in success_values] +
                       [(value, f"{spec}:Goals") for value in _bullets(goals)])
            if entries:
                break
    if not entries:
        for plan in _feature_links(feature, "plan"):
            path = root / plan
            if not path.is_file():
                continue
            text = path.read_text(encoding="utf-8")
            goal = re.search(r"^\*\*Goal:\*\*\s*(.+?)\s*$", text, re.M)
            if goal:
                entries.append((goal.group(1), f"{plan}:Goal"))
            entries.extend((value, f"{plan}:Global Constraints")
                           for value in _bullets(plan_sections(text)["Global Constraints"]))
            if entries:
                break
    if not entries:
        entries = [("no written criteria", "none")]
    return [{"id": f"{feature['key']}.{index}", "feature": feature["key"], "text": text, "source": source}
            for index, (text, source) in enumerate(entries, 1)]


def _merge_sha(root: Path, task: dict) -> str | None:
    """The task's merge sha from its state; None when it has no recorded squad merge.

    shortcut: tasks finished outside the squad are not seen, record their merge sha if that becomes common.
    """
    state_path = runs_dir(root, task["key"]) / "state.json"
    if not state_path.is_file():
        return None
    try:
        merge = json.loads(state_path.read_text(encoding="utf-8")).get("merge_result", {})
    except (OSError, ValueError):
        return None
    return merge.get("detail") if merge.get("kind") == "merged" else None


def _before_recorded_sha(root: Path, task: dict) -> str | None:
    """Develop's sha before the task's ff (`merge_result.before_sha`, recorded by pipeline.merge_one);
    None for merges recorded before it (then `sha^..sha` is the fallback)."""
    state_path = runs_dir(root, task["key"]) / "state.json"
    if not state_path.is_file():
        return None
    try:
        merge = json.loads(state_path.read_text(encoding="utf-8")).get("merge_result", {})
    except (OSError, ValueError):
        return None
    return merge.get("before_sha") if merge.get("kind") == "merged" else None


def _before(host: Path, sha: str, tag: str | None) -> bool:
    """True when the merge is already in a release: contained by `tag`."""
    return tag is None or subprocess.run(["git", "-C", str(host), "merge-base", "--is-ancestor", sha, tag],
                                         capture_output=True).returncode == 0


def _touched_folders(host: Path, sha: str, units: list[dict], before_sha: str | None = None) -> set[str]:
    """Folders of the plugin `units` the merge `sha` touched: `git diff --name-only <before>..<sha>`
    (the whole task range; `before` is develop before the ff), falling back to `<sha>^ <sha>`."""
    folders = {unit["folder"] for unit in units}
    if not folders:
        return set()
    # `<before>..<sha>` when recorded (the whole rebased task range), else the last commit only.
    argv = (["git", "-C", str(host), "diff", "--name-only", f"{before_sha}..{sha}"] if before_sha
            else ["git", "-C", str(host), "diff", "--name-only", f"{sha}^", sha])
    result = subprocess.run(argv, capture_output=True, text=True, encoding="utf-8")
    if result.returncode != 0:
        return folders   # no parent / bad sha: treat every unit as touched (never skip a feature)
    touched = set()
    for path in result.stdout.splitlines():
        top = path.split("/", 1)[0]
        touched.update(folder for folder in folders if folder == top or path == folder or path.startswith(folder + "/"))
    return touched


def features_since(sq, board, repo: str) -> list[dict]:
    """Return done feature-like items with a merged task commit after the relevant release tag.

    On a marketplace repo a merge counts as released only in the tag of a unit whose folder it
    touched: another unit's later tag must not release it."""
    root = Path(sq.root)
    host = root / repo
    items = board.call("list", "--status", "done", "--repo", repo)
    features = [item for item in items if item.get("kind") in ("feature", "nfr", "change")
                and item.get("status") == "done"]
    tasks = [item for item in items if item.get("kind") in ("task", "bug", "chore")
             and item.get("status") == "done"]
    units = release._plugins(host)
    result = []
    for feature in features:
        linked_tasks = [task for task in tasks if task.get("parent") == feature["key"]]
        for task in linked_tasks:
            sha = _merge_sha(root, task)
            if not sha:
                continue
            if units is None:
                tag = release._last_tag(host, "v*")
                if tag and _before(host, sha, tag):
                    continue
                result.append(feature)
                break
            touched = _touched_folders(host, sha, units, _before_recorded_sha(root, task))
            # Released only when every touched unit's tag contains it (a merge shipping both
            # plugins stays listed until both have tagged it); a root-only merge (no folder
            # touched) is released by any unit tag that contains it.
            touched_units = [u for u in units if u["folder"] in touched]
            released = (any(u["last"] and _before(host, sha, u["last"]) for u in units) if not touched_units
                        else all(u["last"] and _before(host, sha, u["last"]) for u in touched_units))
            if not released:
                result.append(feature)
                break
    return result


def write_criteria(path: Path, rows: list[dict]) -> None:
    Path(path).write_text("".join(f"- {row['id']}: {row['text']} (from {row['source']})\n" for row in rows),
                          encoding="utf-8", newline="\n")


def _git_text(repo: Path, *args: str) -> str | None:
    result = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, encoding="utf-8")
    return result.stdout.strip() if result.returncode == 0 else None


def _hub_sha(sq, repo: str) -> str:
    sha = _git_text(hub.hub_path(sq.root, repo), "rev-parse", f"refs/heads/{sq.base_branch}")
    if not sha:
        raise SquadError(f"{repo}: no hub {sq.base_branch}")
    return sha


def _chore_key(board, repo: str) -> str:
    """Find or create the chore `Quality control before release of <repo>` (label quality-control, level high)."""
    title = f"Quality control before release of {repo}"
    for item in board.call("list", "--repo", repo):
        if item.get("kind") == "chore" and item.get("title") == title:
            return item["key"]
    key = board.call("add", "chore", title, "--repo", repo, "--level", "high")["key"]
    board.call("label", key, LABEL)
    return key


def _parse_row(line: str) -> dict | None:
    # Split on unescaped pipes only: a rendered cell escapes its own `|` as `\|`, so the raw
    # `line.split("|")` would cut a criterion containing `|` apart before unescaping.
    cells = [c.strip().replace("\\|", "|") for c in re.split(r"(?<!\\)\|", line.strip().strip("|"))]
    if len(cells) < 5 or cells[0] == "id" or set(cells[0]) <= {"-", " "}:
        return None
    result = cells[1].strip().upper()
    if result not in RESULTS:
        # F3: anything else (FAILED, Fail ❌, N/A) is not a pass; it is unverified.
        result = "CANNOT_CHECK"
    # F4: accepted is read from the evidence cell only (accept() writes it there).
    evidence = cells[2]
    accepted = evidence.removeprefix("accepted:").strip() if evidence.startswith("accepted:") else None
    # A 6th cell, when the rendered report stores it, is the criterion text the row was checked under.
    text = cells[5] if len(cells) > 5 else ""
    return {"id": cells[0], "feature": cells[0].rsplit(".", 1)[0] if "." in cells[0] else cells[0],
            "result": result, "evidence": evidence, "expected_vs_seen": cells[3] if len(cells) > 3 else "",
            "files": cells[4] if len(cells) > 4 else "", "accepted": accepted, "text": text}


def parse_report(path: Path) -> list[dict]:
    """Parse acceptance.md: optional `develop: <sha>` header line, then the table rows."""
    text = Path(path).read_text(encoding="utf-8")
    rows = []
    for line in text.splitlines():
        if line.strip().startswith("|"):
            row = _parse_row(line)
            if row:
                rows.append(row)
    return rows


def report_sha(path: Path) -> str | None:
    try:
        text = Path(path).read_text(encoding="utf-8")
    except OSError:
        return None
    m = re.search(r"^develop:\s*(\S+)", text, re.M)
    return m.group(1) if m else None


def _reports(sq, board, repo: str) -> list[tuple[str, Path]]:
    """All (chore key, acceptance.md) for the repo, newest first by (mtime, board order)."""
    found = []
    for item in board.call("list", "--repo", repo):
        if item.get("kind") != "chore" or item.get("title") != f"Quality control before release of {repo}":
            continue
        path = runs_dir(sq.root, item["key"]) / "acceptance.md"
        if path.exists():
            found.append((path.stat().st_mtime_ns, item["key"], path))
    return [(key, path) for _, key, path in sorted(found, reverse=True)]


def _feature_files(board, feature_key: str) -> set[str]:
    """Repo-relative files of the done tasks under a feature (its task files)."""
    files = set()
    for item in board.call("list", "--repo", _repo_of(board, feature_key)):
        if item.get("parent") == feature_key and item.get("kind") in ("task", "bug", "chore"):
            for f in item.get("files", []):
                files.add(f["path"] if isinstance(f, dict) else str(f))
    return files


def _repo_of(board, key: str) -> str:
    return board.show(key).get("repo") or ""


def _touched(hb: Path, old_sha: str, new_sha: str, files: set[str]) -> bool:
    """True when a commit in old..new touched any of `files` (empty set: touched)."""
    if not files or old_sha == new_sha:
        return old_sha != new_sha and not files
    changed = _git_text(hb, "diff", "--name-only", f"{old_sha}..{new_sha}")
    if changed is None:
        return True
    touched = set(changed.splitlines())
    return bool(touched & files)


def _carried_rows(sq, board, key: str, criteria: list[dict], new_sha: str) -> tuple[list[dict], set[str]]:
    """PASS rows from the previous report whose feature saw no merge touching its task files since.
    Returns (carried rows, ids the agent must check)."""
    prev_path = runs_dir(sq.root, key) / "acceptance.md"
    if not prev_path.exists():
        return [], {row["id"] for row in criteria}
    prev_sha = report_sha(prev_path)
    if not prev_sha or prev_sha == new_sha:
        return [], {row["id"] for row in criteria}
    hb = hub.hub_path(sq.root, board.show(key).get("repo") or "")
    prev = {row["id"]: row for row in parse_report(prev_path)}
    # Texts from the criteria.md of that previous run (5-cell reports written before the text cell).
    prev_texts = _criterion_texts(sq, key)
    for row_id, old_row in prev.items():
        if not old_row.get("text") and row_id in prev_texts:
            old_row["text"] = prev_texts[row_id]
    feature_files: dict[str, set[str]] = {}
    carried, check = [], set()
    for row in criteria:
        feature = row["id"].rsplit(".", 1)[0]
        old = prev.get(row["id"])
        if old and old["result"] == "PASS" and " ".join(old.get("text", "").split()) == " ".join(row["text"].split()):
            if feature not in feature_files:
                feature_files[feature] = _feature_files(board, feature)
            if not _touched(hb, prev_sha, new_sha, feature_files[feature]):
                carried.append({**old, "text": row["text"]})
                continue
        check.add(row["id"])
    return carried, check


def _render_report(sha: str, rows: list[dict]) -> str:
    # The 6th cell stores the criterion text the row was checked under, so a re-run carries a PASS
    # over only when the text is unchanged (see _carried_rows).
    lines = [f"develop: {sha}", "", "| id | result | evidence | expected vs seen | files | text |",
             "|---|---|---|---|---|---|"]
    for row in rows:
        ev = row.get("evidence", "")
        if row.get("accepted"):
            ev = f"accepted: {row['accepted']}"
        cells = [row["id"], row["result"], ev, row.get("expected_vs_seen", ""), row.get("files", ""),
                 row.get("text", "")]
        # Newlines become spaces: a raw newline would break the row across lines and the parsed
        # text would be only its first line (whitespace-normalised on compare in _carried_rows).
        lines.append("| " + " | ".join(str(c).replace("\n", " ").replace("|", "\\|") for c in cells) + " |")
    return "\n".join(lines) + "\n"


def _criterion_texts(sq, key: str) -> dict[str, str]:
    path = runs_dir(sq.root, key) / "criteria.md"
    texts = {}
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            m = re.match(r"^-\s+(\S+):\s+(.*?)(?:\s+\(from .*\))?$", line.strip())
            if m:
                texts[m.group(1)] = m.group(2)
    return texts


def _with_texts(sq, key: str, rows: list[dict]) -> list[dict]:
    texts = _criterion_texts(sq, key)
    return [{**row, "text": texts.get(row["id"], row.get("text", ""))} for row in rows]


def _bug_files(board, feature_key: str, row: dict | None = None) -> list[dict] | None:
    """Files for a FAIL bug: the done task under the feature whose Files match the row's files cell;
    else the union of the done tasks' Files; None when no done task has Files."""
    repo = _repo_of(board, feature_key)
    tasks = [i for i in board.call("list", "--repo", repo)
             if i.get("parent") == feature_key and i.get("kind") in ("task", "bug", "chore")
             and i.get("status") == "done" and i.get("files")]
    if not tasks:
        return None
    wanted = set()
    if row:
        wanted = {p.strip() for p in re.split(r"[,;]", row.get("files", "") or "") if p.strip()}
    if wanted:
        for task in tasks:
            paths = {f["path"] if isinstance(f, dict) else str(f) for f in task["files"]}
            if paths & wanted:
                return task["files"]
    seen, union = set(), []
    for task in tasks:
        for f in task["files"]:
            path = f["path"] if isinstance(f, dict) else str(f)
            if path not in seen:
                seen.add(path)
                union.append(f if isinstance(f, dict) else {"path": path, "action": "modify"})
    return union or None


def _open_bug(board, repo: str, feature: str, title: str) -> str | None:
    """An open (not done) bug with this title under the feature, if one exists (F9: reuse, do not duplicate)."""
    for item in board.call("list", "--repo", repo):
        if item.get("kind") == "bug" and item.get("title") == title and item.get("parent") == feature \
                and item.get("status") != "done":
            return item["key"]
    return None


def _create_bug(board, repo: str, row: dict, files: list[dict] | None) -> str | None:
    feature = row["id"].rsplit(".", 1)[0]
    title = f"Quality control {row['id']} failed"
    existing = _open_bug(board, repo, feature, title)
    if existing:
        return existing
    body = (f"## Observed\n\nCriterion {row['id']} failed: {row.get('expected_vs_seen') or row.get('evidence')}\n\n"
            f"## Expected\n\n{row.get('text', '')}\n\n## Repro\n\n1. Run the product as criteria.md describes.\n\n"
            f"## Where\n\n{repo}: {row.get('files', '')}\n")
    key = board.call("add", "bug", title, "--body", body, "--repo", repo, "--parent", feature)["key"]
    return key


def _sync_bug_files(board, bug_key: str, files: list[dict]) -> None:
    """Set the bug's Files through the board CLI (`edit --file`), so it logs a `files` event, waits
    on the busy timeout, and drops repeated paths instead of breaking UNIQUE(item_id, path)."""
    board.call("edit", bug_key, *[x for f in files for x in ("--file", f"{f.get('action', 'modify')}:{f['path']}")])


def run(sq, board, repo: str) -> "object":
    from .pipeline import Stop
    key = _chore_key(board, repo)
    sha = _hub_sha(sq, repo)
    features = features_since(sq, board, repo)
    criteria = [row for feature in features for row in criteria_for(sq.root, feature)]
    folder = runs_dir(sq.root, key)
    folder.mkdir(parents=True, exist_ok=True)
    carried, check_ids = _carried_rows(sq, board, key, criteria, sha)
    path = folder / "acceptance.md"
    write_criteria(folder / "criteria.md", [r for r in criteria if r["id"] in check_ids])
    if not check_ids:
        # F8: everything carries over; no agent run, just refresh the sha.
        rows = sorted(carried, key=lambda r: [c["id"] for c in criteria].index(r["id"]))
        path.write_text(_render_report(sha, rows), encoding="utf-8", newline="\n")
        return Stop(key, "passed", "passed")
    # F1: the previous report must not survive into this run (carried rows are already read above).
    path.unlink(missing_ok=True)
    # F7: stage review while the rev slot is held, so slots._stale sees the lock as live.
    # Fix round 2: always end done (never back to `before`, e.g. ready, which next_tasks would list);
    # _chore_key/_reports find the chore whatever its stage.
    board.move_stage(key, "review")

    def remove_group() -> None:
        # hold no group, so pipeline._finish never _cleanups this chore (which would delete
        # acceptance.md/criteria.md that accept/require_accepted still need); a dead daemon must never
        # abort the run before acceptance.md is rewritten (F-70), so the InfraError is swallowed here.
        try:
            docker.remove_group(sq, key)
        except InfraError:
            pass

    try:
        # extra=("browser",): the container is created from the browser image, not the base one (F-68).
        outcome = runs.agent_run(
            sq, board, key, kind="rev", role=ROLE, level="high", finish=False, extra=("browser",),
            fresh=lambda h, m, e: h.build_cmd(f"/runs/{key}/criteria.md", ROLE, m, e)) or runs.collect(sq, board, key)
    except BaseException:
        remove_group()   # hold no group even when the run raises, so _finish never _cleanups this chore
        raise
    finally:
        board.move_stage(key, "done")
    if outcome.kind != "ok":
        remove_group()
        return Stop(key, outcome.kind, outcome.detail)
    # The agent wrote acceptance.md for the ids it checked; merge carried PASS rows back in criteria order.
    if not path.exists():
        remove_group()
        return Stop(key, "blocked", "quality control agent wrote no acceptance.md")
    checked = {row["id"]: row for row in parse_report(path)}
    carried_by_id = {r["id"]: r for r in carried}
    rows = []
    for crit in criteria:
        if crit["id"] in checked:
            # F4: only `quality-control accept` sets accepted; clear whatever the agent wrote.
            row = {**checked[crit["id"]], "accepted": None, "text": crit["text"]}
            if row.get("evidence", "").startswith("accepted:"):
                row["evidence"] = row["evidence"].removeprefix("accepted:").strip()
            rows.append(row)
        elif crit["id"] in carried_by_id:
            rows.append(carried_by_id[crit["id"]])
        else:
            # F2: the agent was asked to check this criterion and did not report it.
            rows.append({"id": crit["id"], "feature": crit["feature"], "result": "CANNOT_CHECK",
                         "evidence": "not reported by the quality control agent", "expected_vs_seen": "",
                         "files": "", "accepted": None, "text": crit["text"]})
    path.write_text(_render_report(sha, rows), encoding="utf-8", newline="\n")
    remove_group()   # only after the rewrite: a dead daemon cannot leave the agent's raw file trusted
    failed = [r for r in rows if r["result"] == "FAIL"]
    cannot = [r for r in rows if r["result"] == "CANNOT_CHECK" and not r.get("accepted")]
    if failed:
        detail_parts = []
        for row in failed:
            # F11: Files come from the owning plan task only; none found -> `needs plan` below.
            files = _bug_files(board, row["id"].rsplit(".", 1)[0], row)
            bug = _create_bug(board, repo, row, files)
            if files:
                _sync_bug_files(board, bug, files)
                detail_parts.append(f"{row['id']} -> {bug}")
            else:
                detail_parts.append(f"{row['id']} needs plan")
        ids = ", ".join(r["id"] for r in failed)
        return Stop(key, "failed", f"{ids}: " + "; ".join(detail_parts))
    if cannot:
        detail = ", ".join(f"{r['id']}: {r.get('evidence', '')}" for r in cannot)
        return Stop(key, "cannot_check", detail)
    return Stop(key, "passed", "passed")


def accept(sq, board, repo: str, ids: list[str] | None, reason: str) -> dict:
    reports = _reports(sq, board, repo)
    found = reports[0] if reports else None
    if not found:
        raise SquadError(f"{repo}: no quality control report to accept")
    key, path = found
    rows = parse_report(path)
    wanted = set(ids) if ids else None
    accepted = []
    for row in rows:
        if row["result"] == "CANNOT_CHECK" and (wanted is None or row["id"] in wanted):
            row["accepted"] = reason
            row["evidence"] = f"accepted: {reason}"
            accepted.append(row["id"])
    if ids and not accepted:
        raise SquadError(f"{repo}: no CANNOT_CHECK row for {', '.join(ids)}")
    sha = report_sha(path) or ""
    path.write_text(_render_report(sha, rows), encoding="utf-8", newline="\n")
    return {"repo": repo, "key": key, "sha": sha, "accepted": accepted, "reason": reason, "rows": _with_texts(sq, key, rows)}


def require_accepted(sq, repo: str, sha: str) -> list[dict]:
    """The gate: the newest report matches `sha` and every row is PASS or accepted. Returns its rows (with
    criterion texts) for the release notes; raises SquadError naming the quality-control command otherwise."""
    # repo here is the release repo; the chore is found by title. Board is needed to find it: use sq.root board.
    from .board import Board
    board = Board(sq.root)
    def refuse():
        raise SquadError(f"{repo}: no accepted quality control for develop {sha[:7]}; "
                         f"run 'omi_squad.py quality-control {repo}'")
    # A report for this sha wins over any newer-mtime stale report (duplicate chores, coarse mtimes).
    found = next((r for r in _reports(sq, board, repo) if report_sha(r[1]) == sha), None)
    if not found:
        refuse()
    key, path = found
    rows = _with_texts(sq, key, parse_report(path))
    # F3/F5: refuse unless every row is PASS or accepted; an empty report for this sha is accepted (see run).
    if any(r["result"] != "PASS" and not r.get("accepted") for r in rows):
        refuse()
    return rows


def not_verified(rows: list[dict]) -> list[str]:
    """Release-notes lines for accepted rows: `- <id>: <text> (<reason>)`."""
    return [f"- {r['id']}: {r.get('text', '')} ({r['accepted']})" for r in rows if r.get("accepted")]
