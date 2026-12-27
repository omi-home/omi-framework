"""The branch's own change: HEAD against the merge base of origin/<base> and HEAD, read with git.

No fetching: `origin/<base>` is whatever the clone last saw. `changed` and `diff` ignore renames
(a rename reads as a deletion plus an addition, so nothing is hidden inside it); `added` keeps
rename detection, so a rename target is judged as the added file it is. A base that origin does
not have is a ConfigError, never a silent empty change."""
import subprocess
from pathlib import Path

from omi_lint.shared.domain.config import ConfigError


class GitChange:
    def __init__(self, repo: Path, base: str):
        self._repo = Path(repo)
        self._base = base
        self._fork: str | None = None

    def _git(self, *args: str) -> str:
        result = subprocess.run(["git", "-C", str(self._repo), "-c", "core.quotepath=off", *args],
                                capture_output=True, text=True, encoding="utf-8", errors="replace")
        if result.returncode != 0:
            lines = result.stderr.splitlines()
            raise ConfigError(f"git {' '.join(args)}: {lines[-1] if lines else 'failed'}")
        return result.stdout

    def _show(self, ref_path: str) -> str:
        # A missing path is "" (the file is not there); any other failure is a ConfigError.
        # `ls-tree` decides existence without matching git's (translated) error text.
        ref, _, path = ref_path.partition(":")
        if not self._git("ls-tree", "--name-only", ref, "--", path).strip():
            return ""
        return self._git("show", ref_path)

    def _fork_point(self) -> str:
        if self._fork is None:
            self._fork = self._git("merge-base", f"origin/{self._base}", "HEAD").strip()
        return self._fork

    def changed(self) -> list[str]:
        return self._git("diff", "--name-only", "--no-renames",
                         f"{self._fork_point()}..HEAD").splitlines()

    def added(self) -> list[str]:
        found = []
        for row in self._git("diff", "--name-status", f"{self._fork_point()}..HEAD").splitlines():
            parts = row.split("\t")
            status = parts[0][:1]
            if status == "A" and len(parts) >= 2:
                found.append(parts[1])
            elif status == "R" and len(parts) >= 3:
                found.append(parts[2])
        return found

    def diff(self) -> str:
        return self._git("diff", "--no-renames", "-U0", f"{self._fork_point()}..HEAD")

    def base_text(self, path: str) -> str:
        return self._show(f"{self._fork_point()}:{path}")

    def head_text(self, path: str) -> str:
        return self._show(f"HEAD:{path}")

    def has_test(self, name: str) -> bool:
        pattern = rf"(def|class|func( \([^)]*\))?|void|Task) {name}"
        result = subprocess.run(
            ["git", "-C", str(self._repo), "-c", "core.quotepath=off",
             "grep", "-q", "-w", "-E", "-e", pattern, "HEAD"],
            capture_output=True, text=True, encoding="utf-8", errors="replace")
        if result.returncode == 0:
            return True
        if result.returncode == 1:
            return False
        lines = result.stderr.splitlines()
        raise ConfigError(f"git grep: {lines[-1] if lines else 'failed'}")

    def uncommitted(self) -> int:
        tracked = len(self._git("diff", "--name-only", "HEAD").splitlines())
        untracked = len(self._git("ls-files", "--others", "--exclude-standard").splitlines())
        return tracked + untracked
