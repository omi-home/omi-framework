"""detect: find apps, stacks, databases, migrations folders and verify commands."""
from ..domain.stack_detection import BACKENDS, TEST_COMMANDS, _database, _stack_of
from ..ports import ProjectTree


def detect(root, tree: ProjectTree) -> dict:
    """Return {"config": proposed `skills` section, "notes": [...]}."""
    apps, notes = [], []
    for rel, here, files in tree.walk_dirs(root):
        # Nothing inside a database project is another app (it may hold tooling of its own).
        if any(a["stack"] == "database" and rel.startswith(a["path"] + "/") for a in apps):
            continue
        db_project = tree.database_project(rel, here)
        if db_project:
            apps.append({"path": rel, "stack": "database", "database": db_project, "_tests": False})
            continue
        package = tree.package(here) if "package.json" in files else None
        has_src = "requirements.txt" in files and tree.is_dir(here / "src")
        stack, reason = _stack_of(files, package, has_src)
        if stack is None:
            if reason:
                notes.append(f"{rel}: left out ({reason})")
            continue
        if reason:
            notes.append(f"{rel}: {reason}")
        # A nested folder of the same stack (a csproj under its solution, a sub-package) is part of that app.
        if any(a["stack"] == stack and (a["path"] == "." or rel.startswith(a["path"] + "/")) for a in apps):
            continue
        app = {"path": rel, "stack": stack}
        if stack in BACKENDS:
            db, why = _database(tree.dependency_text(here, files))
            if why:
                notes.append(f"{rel}: {why}")
            if db:
                app["database"] = db
                mig, why = tree.migrations(here, stack)
                if mig:
                    app["migrations"] = mig
                if why:
                    notes.append(f"{rel}: {why}")
        app["_tests"] = (tree.has_tests(here, stack) if stack in TEST_COMMANDS
                         else "test" in ((package or {}).get("scripts") or {}))
        apps.append(app)

    verify = ["make test"] if tree.makefile_test(root) else []
    for a in apps:
        has_tests = a.pop("_tests")
        if verify or a["stack"] == "database":
            continue
        if has_tests:
            a["verify"] = [TEST_COMMANDS.get(a["stack"], "npm test")]
            if a["stack"] == "python":
                notes.append(f"{a['path']}: verify uses pytest-xdist: install pytest and pytest-xdist>=3.2")
        else:
            notes.append(f"{a['path']}: no tests found, no verify command")
    if not apps:
        notes.append("no app of a supported stack found (go, python, dotnet, react, nextjs, database project)")
    return {"config": {"apps": apps, "verify": verify, "mode": "block"}, "notes": notes}
