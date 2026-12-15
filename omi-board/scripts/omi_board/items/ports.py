from dataclasses import dataclass
from typing import ContextManager, Protocol

class ItemsRepo(Protocol):
    def transaction(self) -> ContextManager[None]: ...
    def log_event(self, item_id: int, actor: str, field: str, old, new) -> None: ...

class Templates(Protocol):
    def read(self, kind: str) -> str: ...

@dataclass(frozen=True)
class Ports:
    items: ItemsRepo
    templates: Templates
