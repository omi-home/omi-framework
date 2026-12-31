from dataclasses import dataclass
from typing import Protocol


class Reports(Protocol):
    def add(self, kind: str, plugin: str, title: str, body: str, blocked: bool) -> str: ...
    def update(self, key: str, **fields) -> None: ...
    def get(self, key: str) -> dict: ...
    def list(self) -> list[dict]: ...


@dataclass(frozen=True)
class Ports:
    reports: Reports
