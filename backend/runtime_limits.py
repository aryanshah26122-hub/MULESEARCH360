"""Bound concurrent data workloads without blocking the health-check event loop."""
import asyncio
from threading import Lock
from weakref import WeakKeyDictionary

_loops = WeakKeyDictionary()
_loops_lock = Lock()


class WorkLimiter:
    def __init__(self, max_waiting=8):
        self.semaphore = asyncio.Semaphore(1)
        self.waiting = 0
        self.max_waiting = max_waiting

    async def run(self, work):
        if self.waiting >= self.max_waiting:
            return None
        self.waiting += 1
        try:
            async with self.semaphore:
                return await work()
        finally:
            self.waiting -= 1


def current_limiter():
    loop = asyncio.get_running_loop()
    with _loops_lock:
        limiter = _loops.get(loop)
        if limiter is None:
            limiter = WorkLimiter()
            _loops[loop] = limiter
        return limiter
