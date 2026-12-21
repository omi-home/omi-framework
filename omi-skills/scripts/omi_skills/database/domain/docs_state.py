"""Pure migration/document state rule."""
from omi_skills.shared.domain.violation import Violation


def docs_rule(app, mig_hashes: dict[str, str], doc_hashes: dict[str, str], state: dict) -> tuple[list[Violation], bool]:
    """Return migration/document violations and whether state should be saved."""
    previous = state.setdefault("apps", {}).get(app.path)
    if previous is None:
        state["apps"][app.path] = {"migrations": mig_hashes, "docs": doc_hashes}
        return [], True
    changed = [rel for rel, digest in mig_hashes.items()
               if previous.get("migrations", {}).get(rel) != digest]
    docs_changed = doc_hashes != previous.get("docs", {})
    if changed and not docs_changed:
        docs = app.docs_dir()
        fix = f"update {app.project_path(docs)}/<feature>.md (erDiagram + one line per table)"
        problem = ("table change without a docs update" if app.stack == "database"
                   else "schema migration without a docs/database update")
        return [Violation("db-docs", rel, None, problem, fix) for rel in changed], False
    if not docs_changed:
        return [], False
    # Record docs-only edits too, or a later migration passes on this old docs change.
    state["apps"][app.path] = {"migrations": mig_hashes, "docs": doc_hashes}
    return [], True
