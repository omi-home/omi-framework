import re

from omi_skills.database.domain.sqlparse import Column


def _type(sql_type: str) -> str:
    word = re.split(r"[\s(]", sql_type.strip(), maxsplit=1)[0].lower()
    return word or "unknown"


def er_diagram(tables: dict[str, list[Column]], only: set[str] | None = None) -> str:
    """shortcut: every relationship is ||--o{ (no nullability or 1:1 detection), add when a user asks."""
    lines = ["```mermaid", "erDiagram"]
    for name, cols in tables.items():
        if only is not None and name not in only:
            continue
        lines.append(f"    {name} {{")
        for column in cols:
            key = " PK" if column.name.lower() == "id" else " FK" if column.has_fk else ""
            lines.append(f"        {_type(column.sql_type)} {column.name}{key}")
        lines.append("    }")
    for name, cols in tables.items():
        for column in cols:
            if column.ref and (only is None or name in only or column.ref in only):
                lines.append(f'    {column.ref} ||--o{{ {name} : "{column.name}"')
    lines.append("```")
    return "\n".join(lines)
