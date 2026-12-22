"""Templates: the stack skeletons on disk and the copy into an app."""
from pathlib import Path

from omi_skills.shared.domain.stacks import DB_PROJECT_ENGINES, STACKS

TEMPLATES = Path(__file__).resolve().parents[4] / "templates"


def _template_dir(stack: str, database: str | None) -> Path:
    if stack not in STACKS:
        raise ValueError(f"stack '{stack}' is not one of {', '.join(STACKS)}")
    if stack != "database":
        return TEMPLATES / stack
    if database not in DB_PROJECT_ENGINES:
        raise ValueError("stack 'database' needs --database postgres")
    return TEMPLATES / stack / database


def _copy(source: Path, target: Path, rendered: str) -> list[Path]:
    created = []
    for src in sorted(p for p in source.rglob("*") if p.is_file()):
        dest = target / src.relative_to(source).as_posix().replace("{{name}}", rendered)
        if dest.exists():
            continue
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(src.read_text(encoding="utf-8").replace("{{name}}", rendered), encoding="utf-8", newline="\n")
        created.append(dest)
    return created


class Templates:
    def directory(self, stack, database):
        return _template_dir(stack, database)

    def is_dir(self, path) -> bool:
        return path.is_dir()

    def copy(self, source, target, rendered: str) -> list[Path]:
        return _copy(source, target, rendered)

    def name_of(self, path) -> str:
        return Path(path).resolve().name

    def count(self, source) -> int:
        return sum(1 for f in source.rglob("*") if f.is_file())

    def lint(self, stack) -> dict[str, str]:
        """File name -> text of the stack's linter config templates."""
        folder = TEMPLATES / "lint" / stack
        return {f.name: f.read_text(encoding="utf-8") for f in sorted(folder.iterdir()) if f.is_file()}

    def exists(self, path) -> bool:
        return Path(path).exists()

    def read(self, path) -> str:
        return Path(path).read_text(encoding="utf-8-sig")

    def write(self, path, text: str) -> None:
        Path(path).write_text(text, encoding="utf-8", newline="\n")
