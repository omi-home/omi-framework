"""A repo's release units read from its plugin files and git tags, and the files a release writes.
Implements the release Units, Files and Git ports."""
import json
import subprocess
from pathlib import Path

from ..domain.versions import _semver
from ...shared.adapters.git import Git
from ...shared.domain.squad import Squad


def _last_tag(host: Path, pattern: str) -> str | None:
    describe = subprocess.run(["git", "-C", str(host), "describe", "--tags", "--abbrev=0", "--match", pattern],
                              capture_output=True, text=True)
    return describe.stdout.strip() if describe.returncode == 0 else None


def _commits(host: Path, since: str | None, folder: str | None = None) -> tuple[list[str], list[str]]:
    log = Git().run(host, "log", "--format=%s%x1f%b%x1e", *([f"{since}..HEAD"] if since else []),
                    *(["--", folder] if folder else []))
    pairs = [entry.strip().split("\x1f", 1) for entry in log.split("\x1e") if entry.strip()]
    return [p[0] for p in pairs], [p[1] if len(p) > 1 else "" for p in pairs]


def _plugins(host: Path) -> list[dict] | None:
    """Plugin units of a marketplace repo, or None for a single-repo release (no marketplace, or no unit).

    Each unit: name, folder, last tag, tag prefix, base version (the higher of the last tag's version and
    plugin.json's). The plain `v*` tags belong to the untagged unit whose plugin.json version equals the
    latest `v*` tag or is nearest ahead of it; no unit takes them when two are equally near.
    """
    market = host / ".claude-plugin" / "marketplace.json"
    if not market.exists():
        return None
    units = []
    for plugin in json.loads(market.read_text(encoding="utf-8")).get("plugins", []):
        folder = str(plugin.get("source", "")).removeprefix("./").rstrip("/")
        manifest = host / folder / ".claude-plugin" / "plugin.json"
        if not folder or not manifest.is_file():
            continue
        name = plugin["name"]
        current = _semver(json.loads(manifest.read_text(encoding="utf-8")).get("version"))
        units.append({"name": name, "folder": folder, "last": _last_tag(host, f"{name}-v*"), "prefix": f"{name}-v",
                      "current": current})
    if not units:
        return None
    plain = _last_tag(host, "v*")
    if plain:
        candidates = sorted((u["current"], i) for i, u in enumerate(units)
                            if u["last"] is None and u["current"] >= _semver(plain))
        if candidates and (len(candidates) == 1 or candidates[0][0] != candidates[1][0]):
            owner = units[candidates[0][1]]
            owner["last"], owner["prefix"] = plain, "v"
    for unit in units:
        tagged = _semver(unit["last"][len(unit["prefix"]):]) if unit["last"] else (0, 0, 0)
        unit["base"] = "v%d.%d.%d" % max(tagged, unit.pop("current"))
    return units


def _set_version(path: Path, version: str) -> None:
    data = json.loads(path.read_text(encoding="utf-8"))
    data["version"] = version
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")


def _pending(sq: Squad, repo: str) -> Path:
    return sq.root / ".omi" / "squad" / f"release-{repo.replace('/', '--')}.json"


class PluginFiles:
    """The release units of a repo and the files a release reads and writes in workspace `sq`."""

    def __init__(self, sq: Squad):
        self.sq = sq

    def plugins(self, host: Path) -> list[dict] | None:
        return _plugins(host)

    def last_tag(self, host: Path, pattern: str) -> str | None:
        return _last_tag(host, pattern)

    def commits(self, host: Path, since: str | None, folder: str | None = None) -> tuple[list[str], list[str]]:
        return _commits(host, since, folder)

    def exists(self, path: Path) -> bool:
        return Path(path).exists()

    def read(self, path: Path) -> str | None:
        path = Path(path)
        return path.read_text(encoding="utf-8") if path.exists() else None

    def write(self, path: Path, text: str) -> None:
        Path(path).write_text(text, encoding="utf-8", newline="\n")

    def set_version(self, path: Path, version: str) -> None:
        _set_version(Path(path), version)

    def pending(self, repo: str) -> dict | None:
        path = _pending(self.sq, repo)
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None

    def save_pending(self, repo: str, data: dict) -> None:
        _pending(self.sq, repo).write_text(json.dumps(data), encoding="utf-8")

    def remove_pending(self, repo: str) -> None:
        _pending(self.sq, repo).unlink()


class HostGit(Git):
    """Git and gh on the host, plus a fast-forward that reports whether it could."""

    def fast_forward(self, repo, ref: str) -> bool:
        return subprocess.run(["git", "-C", str(repo), "merge", "-q", "--ff-only", ref]).returncode == 0
