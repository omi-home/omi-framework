from dataclasses import dataclass
from typing import Protocol


class Items(Protocol):
    def add_item(self, prefix: str, kind: str, title: str, *, body: str, priority: str, actor: str) -> str: ...
    def add_label(self, key: str, label: str, actor: str) -> bool: ...
    def set_fields(self, key: str, actor: str, **fields) -> list[str]: ...
    def list_items(self, label: str) -> list[dict]: ...   # item dicts with body


@dataclass(frozen=True)
class Ports:
    items: Items
