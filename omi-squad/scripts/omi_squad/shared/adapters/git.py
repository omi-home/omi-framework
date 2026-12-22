"""Git and gh on the host: the one module that runs them (replaces hub._git, release.run_git/run_gh,
quality._git_text). `run` returns stripped stdout and raises SquadError like release.run_git did; with
`check=False` it returns the stripped stdout ("" on failure) so callers can probe, as hub._git did."""
import subprocess
from pathlib import Path

from ..domain.errors import InfraError, SquadError


class Git:
    def run(self, repo: Path | str, *args: str, check: bool = True) -> str:
        result = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, encoding="utf-8",
                                errors="replace")
        if result.returncode != 0:
            if not check:
                return ""
            last = (result.stderr.strip().splitlines() or [f"exit {result.returncode}"])[-1]
            raise SquadError(f"git {args[0]}: {last}")
        return result.stdout.strip()

    def gh(self, repo: Path | str, *args: str) -> str:
        """`gh` in `repo` (its cwd), as release.run_gh ran it."""
        try:
            result = subprocess.run(["gh", *args], cwd=repo, capture_output=True, text=True, encoding="utf-8")
        except FileNotFoundError:
            raise InfraError("gh not found: install the GitHub CLI and run 'gh auth login'") from None
        if result.returncode != 0:
            raise InfraError(f"gh {args[0]} {args[1]}: {(result.stderr.strip().splitlines() or ['failed'])[-1]}")
        return result.stdout.strip()

    def fast_forward(self, repo: Path | str, ref: str) -> bool:
        """Merge `ref` into the checked-out branch only as a fast-forward; whether it could."""
        return subprocess.run(["git", "-C", str(repo), "merge", "-q", "--ff-only", ref]).returncode == 0
