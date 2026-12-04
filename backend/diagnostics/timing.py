"""
timing.py - High-Resolution Microsecond Timing Services for CADANEST
===================================================================
Provides microsecond-accurate timing context managers and utilities
for performance observability across all geometry pipeline stages.
"""

import time
import functools
from typing import Optional, Callable, Dict, Any


class Timer:
    """High-resolution microsecond timer."""

    def __init__(self, name: str = "operation"):
        self.name = name
        self.start_ns: int = 0
        self.end_ns: int = 0
        self.elapsed_ns: int = 0
        self.is_running: bool = False

    def start(self) -> "Timer":
        self.start_ns = time.perf_counter_ns()
        self.is_running = True
        return self

    def stop(self) -> float:
        """Stops timer and returns elapsed time in milliseconds."""
        self.end_ns = time.perf_counter_ns()
        self.elapsed_ns = self.end_ns - self.start_ns
        self.is_running = False
        return self.elapsed_ms

    @property
    def elapsed_ms(self) -> float:
        """Elapsed time in milliseconds (float with 3 decimal places)."""
        if self.is_running:
            return round((time.perf_counter_ns() - self.start_ns) / 1_000_000.0, 3)
        return round(self.elapsed_ns / 1_000_000.0, 3)

    @property
    def elapsed_s(self) -> float:
        """Elapsed time in seconds."""
        return round(self.elapsed_ms / 1000.0, 4)

    def __enter__(self) -> "Timer":
        self.start()
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.stop()

    def to_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "elapsed_ms": self.elapsed_ms,
            "elapsed_s": self.elapsed_s,
        }


class timed_block:
    """
    Context manager to time a code block and optionally record it into a trace or callback.

    Usage:
        with timed_block("step_read", trace.record_stage):
            shape = reader.OneShape()
    """

    def __init__(self, name: str, callback: Optional[Callable[[str, float], None]] = None):
        self.name = name
        self.callback = callback
        self.timer = Timer(name)

    def __enter__(self) -> Timer:
        self.timer.start()
        return self.timer

    def __exit__(self, exc_type, exc_val, exc_tb):
        elapsed_ms = self.timer.stop()
        if self.callback:
            try:
                self.callback(self.name, elapsed_ms)
            except Exception:
                pass


def timed_function(name: Optional[str] = None):
    """Decorator to measure and log function execution time."""
    def decorator(fn):
        op_name = name or fn.__qualname__

        @functools.wraps(fn)
        def wrapper(*args, **kwargs):
            with Timer(op_name) as t:
                res = fn(*args, **kwargs)
            return res
        return wrapper
    return decorator
