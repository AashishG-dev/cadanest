"""
job_manager.py - Timeout, Progress & Cancellation Wrapper for CADANEST
======================================================================
Wraps expensive OCCT operations with:
  - Configurable timeouts (prevents hangs on corrupt STEP files)
  - Formal JobState lifecycle (QUEUED, RUNNING, CANCELLING, COMPLETED, FAILED, CANCELLED)
  - Cooperative and asynchronous cancellation support (from Electron UI)
  - Progress callback streaming (% to Electron UI)
  - Subprocess isolation (for untrusted or corrupt geometry)

Architecture principle:
  Every expensive operation (import, analyze, unfold, nest) should go
  through the job manager. If an operation hangs, the job manager kills
  it after the timeout and returns a graceful error instead of freezing
  the daemon.
"""

import os
import time
import logging
import threading
import traceback
from enum import Enum
from typing import Callable, Any, Optional, Dict, Tuple
from concurrent.futures import ThreadPoolExecutor, ProcessPoolExecutor, TimeoutError as FuturesTimeoutError

logger = logging.getLogger(__name__)


class JobState(str, Enum):
    QUEUED = "QUEUED"
    RUNNING = "RUNNING"
    CANCELLING = "CANCELLING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


# Default timeouts per operation type (seconds)
DEFAULT_TIMEOUTS = {
    "import": 60,
    "analyze": 120,
    "unfold": 180,
    "unfold_batch": 600,
    "nesting": 300,
    "validation": 30,
    "default": 120,
}


class JobResult:
    """Wraps a job execution result with timing and status metadata."""
    __slots__ = ('success', 'result', 'error', 'elapsed_s', 'timed_out', 'cancelled', 'method', 'state')

    def __init__(self, success: bool, result: Any = None, error: str = None,
                 elapsed_s: float = 0.0, timed_out: bool = False, cancelled: bool = False,
                 method: str = "", state: JobState = JobState.COMPLETED):
        self.success = success
        self.result = result
        self.error = error
        self.elapsed_s = elapsed_s
        self.timed_out = timed_out
        self.cancelled = cancelled
        self.method = method
        self.state = state

    def to_dict(self) -> Dict:
        """Convert to IPC-friendly dict."""
        if self.success:
            return self.result if isinstance(self.result, dict) else {"status": "success", "data": self.result}
        return {
            "status": "error",
            "error": self.error or ("Operation cancelled" if self.cancelled else "Unknown error"),
            "timed_out": self.timed_out,
            "cancelled": self.cancelled,
            "state": self.state.value,
            "elapsed_s": round(self.elapsed_s, 3),
        }


class JobManager:
    """
    Manages execution of expensive geometry operations with timeout,
    cancellation, progress tracking, and subprocess isolation.
    """

    def __init__(self, max_thread_workers: int = 4, max_process_workers: int = 2):
        self._thread_pool = ThreadPoolExecutor(max_workers=max_thread_workers)
        self._process_pool = None  # Lazy-initialized for subprocess isolation
        self._max_process_workers = max_process_workers
        self._active_jobs: Dict[str, Dict] = {}
        self._lock = threading.Lock()
        self._custom_timeouts = dict(DEFAULT_TIMEOUTS)
        logger.info(f"JobManager initialized (threads={max_thread_workers})")

    def set_timeout(self, operation: str, timeout_s: int):
        """Override the default timeout for a specific operation type."""
        self._custom_timeouts[operation] = timeout_s

    def get_timeout(self, operation: str) -> int:
        """Returns the timeout for an operation type."""
        return self._custom_timeouts.get(operation, self._custom_timeouts["default"])

    def cancel_job(self, req_id: str) -> bool:
        """
        Signals an active job to cancel.
        Sets its cancellation event and marks status CANCELLING.
        """
        with self._lock:
            job = self._active_jobs.get(req_id)
            if not job:
                return False
            job["state"] = JobState.CANCELLING
            event = job.get("cancel_event")
            if event:
                event.set()
            future = job.get("future")
            if future and not future.done():
                future.cancel()
            logger.info(f"JobManager: cancel requested for req_id={req_id}")
            return True

    def is_cancelled(self, req_id: str) -> bool:
        """Checks if a job has received a cancellation request."""
        with self._lock:
            job = self._active_jobs.get(req_id)
            if not job:
                return False
            event = job.get("cancel_event")
            return event.is_set() if event else False

    def run_with_timeout(self, func: Callable, args: tuple = (),
                         kwargs: dict = None, timeout_s: int = None,
                         operation: str = "default",
                         fallback: Any = None,
                         req_id: Optional[str] = None) -> JobResult:
        """
        Runs a function with a timeout. If the function exceeds the timeout
        or is cancelled, returns a clean JobResult instead of hanging.
        """
        if kwargs is None:
            kwargs = {}
        if timeout_s is None:
            timeout_s = self.get_timeout(operation)

        cancel_event = threading.Event()
        t_start = time.perf_counter()

        with self._lock:
            actual_req_id = req_id or f"job_{time.time()}_{id(func)}"
            self._active_jobs[actual_req_id] = {
                "method": operation,
                "started_at": time.time(),
                "state": JobState.RUNNING,
                "cancel_event": cancel_event,
                "future": None,
            }

        future = self._thread_pool.submit(func, *args, **kwargs)
        with self._lock:
            if actual_req_id in self._active_jobs:
                self._active_jobs[actual_req_id]["future"] = future

        try:
            result = future.result(timeout=timeout_s)
            elapsed = time.perf_counter() - t_start

            with self._lock:
                is_cancelling = self._active_jobs.get(actual_req_id, {}).get("state") == JobState.CANCELLING

            if is_cancelling:
                return JobResult(
                    success=False,
                    error="Operation cancelled by user",
                    elapsed_s=elapsed,
                    cancelled=True,
                    method=operation,
                    state=JobState.CANCELLED,
                )

            return JobResult(
                success=True,
                result=result,
                elapsed_s=elapsed,
                method=operation,
                state=JobState.COMPLETED,
            )
        except FuturesTimeoutError:
            elapsed = time.perf_counter() - t_start
            logger.warning(f"JobManager: {operation} timed out after {elapsed:.1f}s (limit={timeout_s}s)")
            future.cancel()
            return JobResult(
                success=False,
                error=f"{operation} timed out after {timeout_s}s",
                result=fallback,
                elapsed_s=elapsed,
                timed_out=True,
                method=operation,
                state=JobState.FAILED,
            )
        except Exception as ex:
            elapsed = time.perf_counter() - t_start
            tb = traceback.format_exc()
            logger.error(f"JobManager: {operation} failed after {elapsed:.1f}s: {ex}\n{tb}")
            return JobResult(
                success=False,
                error=str(ex),
                elapsed_s=elapsed,
                method=operation,
                state=JobState.FAILED,
            )
        finally:
            with self._lock:
                if actual_req_id in self._active_jobs:
                    del self._active_jobs[actual_req_id]

    def run_tracked(self, req_id: str, method: str, func: Callable,
                    args: tuple = (), kwargs: dict = None,
                    timeout_s: int = None,
                    progress_callback: Callable = None) -> JobResult:
        """
        Runs a function with timeout and cancellation tracking.
        Supports progress reporting via callback.
        """
        if progress_callback:
            progress_callback(req_id, method, 0, f"Starting {method}...")

        result = self.run_with_timeout(
            func=func, args=args, kwargs=kwargs,
            timeout_s=timeout_s, operation=method,
            req_id=req_id,
        )

        if progress_callback:
            pct = 100 if result.success else 0
            msg = f"{method} completed" if result.success else f"{method} failed: {result.error}"
            progress_callback(req_id, method, pct, msg)

        return result

    def run_isolated(self, func: Callable, args: tuple = (),
                      timeout_s: int = 30, operation: str = "validation") -> JobResult:
        """
        Runs a function in an ISOLATED SUBPROCESS with timeout.
        Use for untrusted STEP geometry where a crash or segfault
        must not bring down the main daemon.
        """
        if self._process_pool is None:
            self._process_pool = ProcessPoolExecutor(max_workers=self._max_process_workers)

        t_start = time.perf_counter()
        future = self._process_pool.submit(func, *args)

        try:
            result = future.result(timeout=timeout_s)
            elapsed = time.perf_counter() - t_start
            return JobResult(success=True, result=result, elapsed_s=elapsed, method=operation, state=JobState.COMPLETED)
        except FuturesTimeoutError:
            elapsed = time.perf_counter() - t_start
            logger.warning(f"JobManager: isolated {operation} timed out after {elapsed:.1f}s")
            future.cancel()
            return JobResult(success=False, error=f"Isolated {operation} timed out", elapsed_s=elapsed, timed_out=True, method=operation, state=JobState.FAILED)
        except Exception as ex:
            elapsed = time.perf_counter() - t_start
            logger.error(f"JobManager: isolated {operation} crashed: {ex}")
            return JobResult(success=False, error=str(ex), elapsed_s=elapsed, method=operation, state=JobState.FAILED)

    def active_jobs(self) -> Dict[str, Dict]:
        """Returns a snapshot of currently active jobs."""
        with self._lock:
            return {
                req_id: {
                    "method": j["method"],
                    "started_at": j["started_at"],
                    "state": j["state"].value if hasattr(j["state"], "value") else str(j["state"]),
                    "age_s": round(time.time() - j["started_at"], 1),
                }
                for req_id, j in self._active_jobs.items()
            }

    def shutdown(self):
        """Shuts down executor pools."""
        try:
            self._thread_pool.shutdown(wait=False)
        except Exception:
            pass
        if self._process_pool:
            try:
                self._process_pool.shutdown(wait=False)
            except Exception:
                pass
        logger.info("JobManager: shut down")


# Module-level singleton
_instance: Optional[JobManager] = None
_instance_lock = threading.Lock()


def get_job_manager() -> JobManager:
    """Returns the global JobManager singleton."""
    global _instance
    if _instance is None:
        with _instance_lock:
            if _instance is None:
                _instance = JobManager()
    return _instance
