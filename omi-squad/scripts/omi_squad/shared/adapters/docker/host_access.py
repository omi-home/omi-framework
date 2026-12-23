"""The host's Docker for the quality control container: its socket, the socket's group and a scratch folder mounted
at the path the Docker host knows. Whoever holds these controls the host: only the `docker-cli` layer gets them."""
import re
import sys
from pathlib import PurePath, PureWindowsPath

from ...domain.errors import InfraError
from ...domain.paths import qc_work_dir
from ...domain.squad import Squad
from . import cli as docker_cli

LAYER = "docker-cli"
SOCKET = "/var/run/docker.sock"
SCRATCH_ENV = "OMI_QC_SCRATCH"


def docker_path(path: PurePath | str, platform: str = sys.platform) -> str:
    """The path the Docker host knows `path` by: bind mounts are resolved there, not in the container that asks."""
    if platform != "win32":
        return str(path)
    windows = PureWindowsPath(path)
    if not re.fullmatch(r"[A-Za-z]:", windows.drive):
        raise InfraError(f"quality_control_docker needs a workspace on a drive letter, not {path}")
    return "/".join(["/run/desktop/mnt/host", windows.drive[0].lower(), *windows.parts[1:]])


def _bind(source: PurePath | str, target: str) -> list[str]:
    """`--mount`, never `-v`: a missing source must fail, not become an empty folder on the host. Its value is
    read as CSV, so a field with a comma is quoted."""
    fields = (f"source={source}", f"target={target}")
    return ["--mount", ",".join(["type=bind", *(f'"{f}"' if "," in f else f for f in fields)])]


def run_args(sq: Squad, owner: str, image: str) -> list[str]:
    """The `docker run` arguments that give the owner's container the host's Docker, tried on `image` first."""
    scratch = qc_work_dir(sq, owner)
    known = docker_path(scratch)
    scratch.mkdir(parents=True, exist_ok=True)
    socket = _bind(SOCKET, SOCKET)
    try:
        gid = docker_cli.run(["docker", "run", "--rm", *socket, image, "stat", "-c", "%g", SOCKET]).stdout.strip()
        if not gid.isdigit():
            raise InfraError(f"no group id for {SOCKET}")
        args = [*socket, *_bind(scratch, known), "--group-add", gid, "-e", f"{SCRATCH_ENV}={known}"]
        docker_cli.run(["docker", "run", "--rm", "-u", "node", *args, image,
                        "docker", "version", "--format", "{{.Server.Version}}"])
    except InfraError as exc:
        raise InfraError("quality_control_docker is on but the host's Docker socket cannot be reached: "
                         f"{exc}") from exc
    return args
