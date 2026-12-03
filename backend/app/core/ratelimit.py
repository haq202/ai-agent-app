import time
from collections import defaultdict, deque


class FailureLimiter:
    """Giới hạn số lần thất bại theo khóa. Lưu trong bộ nhớ, mất khi restart."""

    def __init__(self, max_failures: int = 5, window_seconds: int = 900) -> None:
        self.max_failures = max_failures
        self.window = window_seconds
        self._events: dict[str, deque[float]] = defaultdict(deque)

    def _prune(self, key: str) -> deque[float] | None:
        queue = self._events.get(key)
        if queue is None:
            return None
        now = time.monotonic()
        while queue and now - queue[0] > self.window:
            queue.popleft()
        if not queue:
            del self._events[key]
            return None
        return queue

    def is_blocked(self, key: str) -> bool:
        queue = self._prune(key)
        return queue is not None and len(queue) >= self.max_failures

    def retry_after(self, key: str) -> int:
        queue = self._prune(key)
        if not queue:
            return 0
        return max(1, int(self.window - (time.monotonic() - queue[0])))

    def record_failure(self, key: str) -> None:
        self._events[key].append(time.monotonic())

    def reset(self, key: str) -> None:
        self._events.pop(key, None)