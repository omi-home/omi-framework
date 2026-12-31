"""Pure migration/document state rule."""
import re

from omi_lint.shared.domain.violation import Violation


_BLOCK = re.compile(r"^\s*erDiagram\b(.*?)^\s*```", re.M | re.S)
_NAME = r'"?([\w.-]+)"?(?:\[[^\]]*\])?(?::::\w+)?'
_ENTITY = re.compile(rf"^{_NAME}\s*(?:\{{.*)?$")
_SYMBOLS = r"[|o}{]{2}(?:--|\.\.)[|o}{]{2}"
_WORDS = r"(?:(?:only|zero|one|many|or|more|to|optionally|\d+\+?|many\(\d+\))\s+)+"
_RELATION = re.compile(rf"^{_NAME}\s*(?:{_SYMBOLS}|{_WORDS})\s*{_NAME}(?:\s*:.*)?$", re.I)


def diagram_tables(text: str) -> set[str]:
    """Entities and both ends of each relationship in the erDiagram blocks of a Markdown text."""
    names: set[str] = set()
    for block in _BLOCK.findall(text + "\n```"):
        inside = False
        for raw in block.splitlines():
            line = raw.strip()
            if inside:
                inside = "}" not in line
            elif relation := _RELATION.match(line):
                names.update(relation[i] for i in (1, 2))
            elif entity := _ENTITY.match(line):
                names.add(entity[1])
                inside = "{" in line and "}" not in line
    return names


def docs_rule(app, mig_hashes: dict[str, str], doc_hashes: dict[str, str], state: dict,
              created: dict[str, set[str]] | None = None,
              diagram: set[str] = frozenset()) -> tuple[list[Violation], bool]:
    """Return migration/document violations and whether state should be saved.

    `created` maps a migration file to the tables it creates; `diagram` is what the docs' diagrams name.
    """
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
    # `sales.orders` in the diagram stands for `orders`.
    drawn = {name.lower().rsplit(".", 1)[-1] for name in diagram}
    missing = [Violation("db-docs", rel, None, f"table '{name}' is in no erDiagram of the docs",
                         f"add '{name}' to the erDiagram in {app.project_path(app.docs_dir())}/<feature>.md")
               for rel in changed for name in sorted((created or {}).get(rel, ()))
               if name.lower() not in drawn]
    if missing:
        return missing, False
    # Record docs-only edits too, or a later migration passes on this old docs change.
    state["apps"][app.path] = {"migrations": mig_hashes, "docs": doc_hashes}
    return [], True
