import threading
from collections import deque
from datetime import datetime
from typing import Any


class NightSignalStore:
    def __init__(self, max_items: int = 5000) -> None:
        self._items: deque[dict[str, Any]] = deque(maxlen=max_items)
        self._lock = threading.Lock()

    def add(self, item: dict[str, Any]) -> None:
        with self._lock:
            self._items.append(item)

    def latest(self, limit: int = 50) -> list[dict[str, Any]]:
        with self._lock:
            return list(self._items)[-limit:][::-1]

    def since(self, timestamp: datetime) -> list[dict[str, Any]]:
        with self._lock:
            return [item for item in self._items if item["created_at"] >= timestamp]
