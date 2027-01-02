"""scaffold: copy a stack's skeleton into an app through the templates port."""
from omi_skills.shared.domain.stacks import to_kebab, to_pascal, to_snake

from ..ports import Templates

NAME_CASE = {"go": to_kebab, "python": to_snake, "dotnet": to_pascal, "react": to_kebab, "nextjs": to_kebab,
             "typescript": to_kebab, "postgres": to_snake}


def scaffold(root, app_path: str, stack: str, templates: Templates, name: str | None = None,
             database: str | None = None, settings: dict | None = None) -> list[str]:
    """Copy the stack's skeleton into the app; return the project-relative paths created."""
    app_path = app_path.replace("\\", "/").removeprefix("./").strip("/") or "."
    for app in ((settings or {}).get("skills") or {}).get("apps") or []:
        entry = str(app.get("path", "")).replace("\\", "/").removeprefix("./").strip("/") or "."
        if entry == app_path and "layers" in app:
            raise ValueError(f"app '{app_path}' declares its own layers; the template is for the feature layout")
    source = templates.directory(stack, database)
    app_dir = root / app_path
    target = app_dir / "src" if stack == "nextjs" and templates.is_dir(app_dir / "src" / "app") else app_dir
    rendered = NAME_CASE[database if stack == "database" else stack](name or templates.name_of(app_dir))
    return [dest.relative_to(root).as_posix() for dest in templates.copy(source, target, rendered)]
