from dataclasses import dataclass


@dataclass(frozen=True)
class Violation:
    rule: str
    path: str
    line: int | None
    problem: str
    fix: str

    @property
    def key(self) -> str:
        # No line number: edits above a violation keep it baselined.
        return f"{self.rule}|{self.path}|{self.problem}"

    def format(self) -> str:
        where = self.path if self.line is None else f"{self.path}:{self.line}"
        return f"{where}: [{self.rule}] {self.problem} → {self.fix}"

    def as_dict(self) -> dict:
        return {"rule": self.rule, "path": self.path, "line": self.line,
                "problem": self.problem, "fix": self.fix}
