"""Tiny in-process metrics registry with counter + latency percentiles."""
from __future__ import annotations

import re
import threading
from collections import defaultdict


def _sanitize(name: str) -> str:
    return re.sub(r"[^a-zA-Z0-9_]", "_", name)


class Metrics:
    def __init__(self) -> None:
        self._counters: dict[str, int] = defaultdict(int)
        self._timings: dict[str, list[float]] = defaultdict(list)
        self._lock = threading.Lock()

    def incr(self, name: str, amount: int = 1) -> None:
        with self._lock:
            self._counters[name] += amount

    def observe(self, name: str, ms: float) -> None:
        with self._lock:
            self._timings[name].append(ms)

    @staticmethod
    def _percentile(values: list[float], p: float) -> float:
        if not values:
            return 0.0
        ordered = sorted(values)
        idx = min(len(ordered) - 1, int(round((p / 100.0) * (len(ordered) - 1))))
        return round(ordered[idx], 2)

    def snapshot(self) -> dict:
        with self._lock:
            timings = {
                name: {
                    "count": len(values),
                    "p50": self._percentile(values, 50),
                    "p95": self._percentile(values, 95),
                    "p99": self._percentile(values, 99),
                }
                for name, values in self._timings.items()
            }
            counters = dict(self._counters)
        return {"counters": counters, "timings": timings}

    def prometheus(self) -> str:
        """Render metrics in Prometheus text exposition format."""
        lines = [
            "# HELP winback_up Whether the winback process is running.",
            "# TYPE winback_up gauge",
            "winback_up 1",
        ]
        with self._lock:
            counters = dict(self._counters)
            timings = {name: list(values) for name, values in self._timings.items()}

        for name, value in sorted(counters.items()):
            metric = _sanitize(name)
            lines.append(f"# TYPE winback_{metric}_total counter")
            lines.append(f"winback_{metric}_total {value}")

        for name, values in sorted(timings.items()):
            metric = _sanitize(name)
            for p in (50, 95, 99):
                lines.append(f"winback_{metric}_p{p} {self._percentile(values, p)}")

        return "\n".join(lines) + "\n"


metrics = Metrics()
