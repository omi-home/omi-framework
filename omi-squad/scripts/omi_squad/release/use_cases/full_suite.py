"""Every app's verify and lint commands on hub develop, in an owner's gate container."""
from ..ports import Ports
from ...shared.domain.paths import hub_path
from ...shared.domain.squad import Squad, lint_entries, verify_entries


def full_suite(p: Ports, sq: Squad, repo: str, owner: str = "release") -> tuple[bool, str]:
    """Every app's verify, then its lint commands on hub develop, in `owner`'s gate container (the caller removes
    the owner's group)."""
    p.images.ensure_image()
    name = p.containers.ensure(owner, "gate", home=None, work=False)
    for host, target in ((sq.root / ".omi" / "omi-setting.json", "/ws/.omi/omi-setting.json"),):
        p.containers.write_file(name, target, p.files.read(host))
    p.jobs.job(name, "slot_job", "prepare", "--repo", f"/ws/{repo}", "--hub",
               f"/hub/{hub_path(sq, repo).name}", "--branch", sq.base_branch, "--base", sq.base_branch)
    lines, ok = [], True
    commands = [(app, cmd) for app in sq.apps if p.repos.repo_of(app["path"]) == repo
                for cmd, _ in verify_entries(app) + lint_entries(app)]
    for i, (app, cmd) in enumerate(commands, start=1):   # one log per command, named as the pipeline gate names its logs
        log = f"{owner}-{repo.replace('/', '--')}-{i}.log"
        done = p.jobs.job(name, "gate_job", "verify", "--cwd", f"/ws/{app['path']}",
                          "--log", f"/runs/{log}", "--", cmd)
        ok &= done["ok"]
        lines.append(f"{cmd}: ok" if done["ok"] else f"{cmd}: FAIL exit {done['exit']} (full log /runs/{log})")
    return ok, "\n".join(lines) or "(no verify or lint commands)"
