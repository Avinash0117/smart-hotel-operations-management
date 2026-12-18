"""Structured logging with an in-memory ring buffer for dashboard inspection."""

from __future__ import annotations

import logging
from collections import deque
from datetime import datetime, timezone
from typing import Any


class MemoryLogHandler(logging.Handler):
    """Stores recent log records in memory for the System Logs view."""

    def __init__(self, maxlen: int = 500) -> None:
        super().__init__()
        self.records: deque[dict[str, Any]] = deque(maxlen=maxlen)

    def emit(self, record: logging.LogRecord) -> None:
        entry = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": self.format(record),
        }
        self.records.appendleft(entry)


memory_log_handler = MemoryLogHandler(maxlen=600)


def setup_logging(level: str = "INFO") -> None:
    """Configure console + in-memory structured logging."""
    fmt = logging.Formatter("%(asctime)s | %(levelname)-7s | %(name)s | %(message)s")
    memory_log_handler.setFormatter(fmt)

    root = logging.getLogger()
    root.setLevel(getattr(logging, level.upper(), logging.INFO))

    if not any(isinstance(h, MemoryLogHandler) for h in root.handlers):
        root.addHandler(memory_log_handler)

    if not any(
        isinstance(h, logging.StreamHandler) and not isinstance(h, MemoryLogHandler)
        for h in root.handlers
    ):
        stream_handler = logging.StreamHandler()
        stream_handler.setFormatter(fmt)
        root.addHandler(stream_handler)


def get_recent_logs(limit: int = 150, level: str | None = None) -> list[dict[str, Any]]:
    """Return recent logs from the ring buffer."""
    items = list(memory_log_handler.records)
    if level:
        lvl = level.upper()
        items = [x for x in items if x["level"] == lvl]
    return items[:limit]
