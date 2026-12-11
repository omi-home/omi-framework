"""Docker CLI runner: every docker call goes through run(), so tests can replace it."""
import subprocess

from ...domain.errors import InfraError
from ...domain.naming import label
from ...domain.squad import Squad

DAEMON_DOWN = "Docker daemon không chạy: mở Docker Desktop rồi chạy lại"


class DockerTimeout(InfraError):
    """A docker call that ran past its timeout: an InfraError like any other, told apart so a hung harness
    run stops as `stalled` instead of `infra`. Carries the partial stdout/stderr the call produced by then
    (TimeoutExpired's output/stderr, decoded), so the caller can keep the stalled run's last output."""

    def __init__(self, message: str, *, stdout: str = "", stderr: str = ""):
        super().__init__(message)
        self.stdout, self.stderr = stdout, stderr


def run(argv: list[str], *, input: str | None = None, check: bool = True,
        timeout: int | None = None, env: dict[str, str] | None = None) -> subprocess.CompletedProcess:
    """`env` (full process env) only when a docker call must carry values it names with `-e NAME`."""
    try:
        result = subprocess.run(argv, input=input, capture_output=True, text=True, encoding="utf-8",
                                errors="replace", timeout=timeout, env=env)
    except FileNotFoundError:
        raise InfraError("docker not found: install Docker Desktop") from None
    except subprocess.TimeoutExpired as expired:
        # TimeoutExpired carries bytes even with text=True (older Pythons: output as bytes, stdout None).
        decode = lambda part: part.decode("utf-8", "replace") if isinstance(part, bytes) else (part or "")
        raise DockerTimeout(f"docker {argv[1]} timed out after {timeout} s",
                            stdout=decode(expired.output), stderr=decode(expired.stderr)) from None
    if check and result.returncode != 0:
        last = (result.stderr.strip().splitlines() or [f"exit {result.returncode}"])[-1]
        raise InfraError(f"docker {argv[1]}: {last}")
    return result


def lines(result: subprocess.CompletedProcess) -> list[str]:
    return [line.strip() for line in result.stdout.splitlines() if line.strip()]


def ensure_daemon() -> None:
    try:
        down = run(["docker", "info"], check=False).returncode != 0
    except InfraError:
        down = True
    if down:
        raise InfraError(DAEMON_DOWN)


def containers(sq: Squad, all_: bool) -> list[str]:
    """Names of the workspace's containers (running only, or all with `all_`), by label."""
    return lines(run(["docker", "ps", *(["-a"] if all_ else []), "--filter", f"label={label(sq)}",
                      "--format", "{{.Names}}"]))
