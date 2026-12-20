"""Bounded in-process replay protection and cancellation for DSH browser tasks."""
from __future__ import annotations

from collections import OrderedDict
from contextlib import contextmanager
import re
import threading
import time


class BrowserJob:
    """A task may span several pages. A single page's stop is still local."""

    def __init__(self, attempt):
        self.attempt = attempt
        self.stop = threading.Event()
        self._lock = threading.Lock()
        self._pages = []

    def page_stop(self):
        with self._lock:
            event = threading.Event()
            if self.stop.is_set():
                event.set()
            else:
                self._pages.append(event)
            return event

    def cancel(self):
        with self._lock:
            self.stop.set()
            for event in self._pages:
                event.set()

    def check(self):
        if self.stop.is_set():
            raise InterruptedError("DSH 已停止本次浏览器任务")


@contextmanager
def task_lock(lock, job):
    """Allow a waiting task to exit even if a different request holds the lock."""
    if job is None:
        with lock:
            yield
        return
    job.check()
    while not lock.acquire(timeout=.05):
        job.check()
    try:
        job.check()
        yield
    finally:
        lock.release()


class BrowserJobs:
    """Keep call IDs, never requests, credentials, screenshots or old responses.

    call_id is stable for a DSH tool invocation. attempt_id identifies its
    individual HTTP sender, so cancelling a duplicate cannot stop the original.
    Both are scoped to the conversation. Only the server-side plugin sets them.
    """

    def __init__(self, *, maximum=4096, ttl=600, clock=time.monotonic):
        self._lock = threading.Lock()
        self._clock = clock
        self._maximum = maximum
        self._ttl = ttl
        self._active = {}
        self._done = OrderedDict()
        self._cancelled = OrderedDict()

    def _remember(self, cache, key):
        cache[key] = self._clock() + self._ttl
        cache.move_to_end(key)
        while len(cache) > self._maximum:
            cache.popitem(last=False)

    def _expire(self):
        now = self._clock()
        for cache in (self._done, self._cancelled):
            while cache and next(iter(cache.values())) <= now:
                cache.popitem(last=False)

    def dispatch(self, session, payload, execute, *, cancel=False):
        call_id, attempt = payload.get('call_id'), payload.get('attempt_id')
        if (not isinstance(call_id, str) or not re.fullmatch('[0-9a-f]{64}', call_id)
                or not isinstance(attempt, str) or not re.fullmatch('[0-9a-f]{32}', attempt)):
            return {'ok': False, 'action_sent': False, 'error_code': 'INVALID_TASK_ID'}
        key = session, call_id
        with self._lock:
            self._expire()
            active = self._active.get(key)
            if cancel:
                if active and active.attempt == attempt:
                    active.cancel()
                    return {'ok': True, 'stopping': True}
                if not active and key not in self._done:
                    # Cancellation can reach the HTTP server before the task.
                    self._remember(self._cancelled, (key, attempt))
                return {'ok': True, 'stopping': False}
            if active or key in self._done:
                return {'ok': False, 'action_sent': False, 'outcome_unknown': True,
                        'error_code': 'TASK_ALREADY_RECEIVED', 'running': bool(active),
                        'error': '本次调用已接收，未重复执行。请核对原标签页的执行结果。'}
            if (key, attempt) in self._cancelled:
                self._remember(self._done, key)
                return {'ok': False, 'action_sent': False, 'error_code': 'TASK_CANCELLED'}
            if len(self._active) >= 256:
                return {'ok': False, 'action_sent': False, 'error_code': 'BROWSER_BUSY'}
            job = self._active[key] = BrowserJob(attempt)
        try:
            result = execute(payload.get('task'), session_id=session, job=job)
            if job.stop.is_set():
                # A late stop may arrive after one environment has completed.
                # Keep that receipt, but never call a partial task a success.
                return {**result, 'ok': False, 'error_code': 'TASK_CANCELLED',
                        'outcome_unknown': True, 'error': '任务已停止，请核对已完成的步骤，不要直接重放。'}
            return result
        except InterruptedError:
            return {'ok': False, 'error_code': 'TASK_CANCELLED', 'outcome_unknown': True,
                    'error': '任务已停止，请核对已完成的步骤，不要直接重放。'}
        finally:
            with self._lock:
                self._active.pop(key, None)
                self._remember(self._done, key)
