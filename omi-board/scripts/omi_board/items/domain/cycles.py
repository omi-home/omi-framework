from typing import Callable

def cycle_path(item_id: int, depends_on_id: int, depends_of: Callable[[int], list[int]]) -> list[int] | None:
    previous, queue = {depends_on_id: None}, [depends_on_id]
    while queue:
        current = queue.pop(0)
        if current == item_id:
            path = []
            while current is not None:
                path.append(current)
                current = previous[current]
            return [item_id] + path[::-1]
        for nxt in depends_of(current):
            if nxt not in previous:
                previous[nxt] = current
                queue.append(nxt)
    return None
