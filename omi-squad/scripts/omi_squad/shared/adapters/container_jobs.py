"""Container jobs: `/opt/omi/jobs/<job>.py` in a container and workspace slot preparation."""
import json
import os
from pathlib import Path

from ..domain.errors import InfraError
from ..domain.paths import hub_path
from ..domain.squad import Squad
from .docker.containers import DockerContainers


class ContainerJobs:
    """Runs the image's jobs in the workspace's containers (`sq` is its settings)."""

    def __init__(self, sq: Squad, containers: DockerContainers):
        self.sq, self.containers = sq, containers

    def job(self, name: str, job_name: str, *args: str) -> dict:
        """Run /opt/omi/jobs/<job_name>.py in container `name`; its JSON, or InfraError with the job's error."""
        result = self.containers.exec_(name, ["python3", f"/opt/omi/jobs/{job_name}.py", *args], check=False)
        try:
            data = json.loads(result.stdout)
        except ValueError:
            data = {"error": (result.stderr.strip().splitlines() or ["no output"])[-1]}
        if result.returncode != 0:
            raise InfraError(f"{job_name} {args[0]} in {name}: {data.get('error')}")
        return data

    def prepare_slot(self, name: str, repo: str, key: str, keep_work: bool = False) -> dict:
        """Workspace files of the container, then the task branch. `keep_work` pushes the slot's unpushed
        engineer work first. The harness's own files (the role's rules) are written before each run, not here."""
        sq = self.sq
        for host, target in ((sq.root / ".omi" / "omi-setting.json", "/ws/.omi/omi-setting.json"),
                             (sq.root / ".omi" / "state" / "state.json", "/ws/.omi/state/state.json"),
                             (sq.root / ".omi" / "state" / "baseline.json", "/ws/.omi/state/baseline.json")):
            text = host.read_text(encoding="utf-8") if host.exists() else None
            if text is not None:
                if host.name == "omi-setting.json":
                    text = _setting_for_repo(text, sq.root, repo)
                self.containers.write_file(name, target, text)
        argv = ["prepare", "--repo", f"/ws/{repo}", "--hub", f"/hub/{hub_path(sq, repo).name}",
                "--branch", f"task/{key}", "--base", sq.base_branch]
        if keep_work:
            argv += ["--keep-work", "--message", f"chore: leftovers of {key}"]
        return self.job(name, "slot_job", *argv)


def _setting_for_repo(text: str, root: Path, repo: str) -> str:
    """The host config with `skills.apps` cut to the apps inside `repo`; paths are relative to /ws as on the host."""
    setting = json.loads(text)
    skills = setting.get("skills")
    if not isinstance(skills, dict) or not isinstance(skills.get("apps"), list):
        return text
    kept = []
    for app in skills["apps"]:
        path = Path(str(app.get("path", "")).replace("\\", "/"))
        if path.is_absolute():
            try:
                path = path.relative_to(root)
            except ValueError:
                continue
        rel = os.path.normpath(path.as_posix()).replace("\\", "/")
        if rel == repo or rel.startswith(repo + "/"):
            kept.append({**app, "path": rel})
    return json.dumps({**setting, "skills": {**skills, "apps": kept}}, indent=2) + "\n"
