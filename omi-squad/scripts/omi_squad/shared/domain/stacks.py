"""Stacks: which image layers a workspace's apps need, and the role skills each image carries."""
from ..domain.errors import ConfigError

STACK_LAYERS = ("go", "python", "dotnet")
NO_LAYER = ("react", "nextjs", "typescript", "database", "plugin")   # node is in the base image; a database project needs only its engine
DATABASE_LAYERS = ("postgres",)
ROLE_SKILLS = {
    "engineer": ("execute", "lean", "debug", "backend", "database", "ui-design", "e2e", "commit"),
    "reviewer": ("review", "audit"),
    "quality-control-engineer": ("quality-control", "e2e"),
}


def stacks_of(apps: list[dict]) -> list[str]:
    stacks = set()
    for i, app in enumerate(apps):
        stack = app.get("stack")
        if stack in STACK_LAYERS:
            stacks.add(stack)
        elif stack not in NO_LAYER:
            raise ConfigError(f".omi/omi-setting.json: skills.apps[{i}].stack '{stack}' has no squad image layer")
        if app.get("database") in DATABASE_LAYERS:
            stacks.add(app["database"])
    return sorted(stacks)
