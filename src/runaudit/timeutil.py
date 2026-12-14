"""Durations like 30m, 24h, 7d, and the time window a command covers."""

from __future__ import annotations

import re
import time
from dataclasses import dataclass

_UNITS = {"s": 1, "m": 60, "h": 3600, "d": 86400, "w": 604800}


def parse_duration(text: str) -> int:
    """'90m' -> 5400 seconds. Accepts s, m, h, d, w."""
    match = re.fullmatch(r"\s*(\d+)\s*([smhdw])\s*", text or "")
    if not match or int(match.group(1)) == 0:
        raise ValueError(f"not a duration: {text!r} (use e.g. 30m, 24h, 7d)")
    return int(match.group(1)) * _UNITS[match.group(2)]


@dataclass(frozen=True)
class Window:
    start_ns: int
    end_ns: int
    label: str

    @classmethod
    def last(cls, since: str, now: float | None = None) -> "Window":
        end = time.time() if now is None else now
        start = end - parse_duration(since)
        return cls(int(start * 1e9), int(end * 1e9), since)

    @property
    def seconds(self) -> int:
        return max(1, (self.end_ns - self.start_ns) // 1_000_000_000)

    def to_dict(self) -> dict:
        return {
            "since": self.label,
            "start": _iso(self.start_ns),
            "end": _iso(self.end_ns),
        }


def _iso(ns: int) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(ns / 1e9))
