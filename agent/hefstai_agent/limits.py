"""In-memory rate limits and a daily spend cap.

Lab simplification: counters live in memory and reset when the container restarts.
"""
from __future__ import annotations

import time
from collections import defaultdict, deque
from datetime import datetime, timezone


class SlidingWindowLimiter:
    def __init__(self, limit: int, window_seconds: int = 3600):
        self.limit = limit
        self.window = window_seconds
        self._events: dict[str, deque[float]] = defaultdict(deque)

    def allow(self, key: str, now: float | None = None) -> bool:
        current = time.time() if now is None else now
        q = self._events[key]
        while q and q[0] <= current - self.window:
            q.popleft()
        if len(q) >= self.limit:
            return False
        q.append(current)
        return True


class DailyBudget:
    def __init__(self, budget_usd: float, price_input_per_mtok: float, price_output_per_mtok: float):
        self.budget = budget_usd
        self.price_in = price_input_per_mtok
        self.price_out = price_output_per_mtok
        self._day = self._today()
        self.spent = 0.0

    @staticmethod
    def _today() -> str:
        return datetime.now(timezone.utc).date().isoformat()

    def _roll(self) -> None:
        if self._today() != self._day:
            self._day, self.spent = self._today(), 0.0

    def exhausted(self) -> bool:
        self._roll()
        return self.spent >= self.budget

    def record_usd(self, cost: float) -> None:
        """Add a cost computed with another model's prices (the triage call)."""
        self._roll()
        self.spent += cost

    def record(self, input_tokens: int, output_tokens: int) -> float:
        self._roll()
        cost = (input_tokens * self.price_in + output_tokens * self.price_out) / 1_000_000
        self.spent += cost
        return cost
