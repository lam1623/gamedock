"""Run service calls on a private thread pool and deliver results on the GUI thread.

Every task has a key (for example ``prepare:<game id>``). A key that is already running is
refused, which is how the window prevents duplicate actions. Results and errors arrive through
queued signals into :class:`TaskRunner`, a QObject that lives on the GUI thread, so callbacks
always run on the GUI thread. The runner never cancels or kills anything: a running service
call is allowed to finish, and :attr:`TaskRunner.idle` fires when nothing is left.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal, Slot

Callback = Callable[[Any], None]
ErrorCallback = Callable[[str], None]


class _Signals(QObject):
    done = Signal(str, object)
    failed = Signal(str, str)


class _Task(QRunnable):
    def __init__(self, key: str, work: Callable[[], Any], signals: _Signals) -> None:
        super().__init__()
        self.setAutoDelete(True)
        self._key = key
        self._work = work
        self._signals = signals

    def run(self) -> None:  # worker thread
        try:
            result = self._work()
        except Exception as exc:  # noqa: BLE001 - any service failure becomes a visible message
            self._signals.failed.emit(self._key, str(exc) or type(exc).__name__)
        else:
            self._signals.done.emit(self._key, result)


class TaskRunner(QObject):
    """Keyed background execution with GUI-thread callbacks."""

    idle = Signal()

    def __init__(self, parent: QObject | None = None, max_threads: int = 4) -> None:
        super().__init__(parent)
        self._pool = QThreadPool(self)
        self._pool.setMaxThreadCount(max_threads)
        self._signals = _Signals(self)
        self._signals.done.connect(self._on_done)
        self._signals.failed.connect(self._on_failed)
        self._pending: dict[str, tuple[Callback, ErrorCallback]] = {}

    def is_busy(self, key: str) -> bool:
        return key in self._pending

    def any_busy(self, prefix: str = "") -> bool:
        return any(key.startswith(prefix) for key in self._pending)

    @property
    def active_count(self) -> int:
        return len(self._pending)

    def start(
        self,
        key: str,
        work: Callable[[], Any],
        on_done: Callback,
        on_error: ErrorCallback,
    ) -> bool:
        """Start ``work`` in the pool unless ``key`` is already running."""
        if key in self._pending:
            return False
        self._pending[key] = (on_done, on_error)
        self._pool.start(_Task(key, work, self._signals))
        return True

    def wait(self, msecs: int = -1) -> bool:
        """Block until running work ends; only for shutdown paths and tests."""
        return self._pool.waitForDone(msecs)

    @Slot(str, object)
    def _on_done(self, key: str, result: object) -> None:
        on_done, _ = self._pending.pop(key)
        try:
            on_done(result)
        finally:
            self._emit_idle()

    @Slot(str, str)
    def _on_failed(self, key: str, message: str) -> None:
        _, on_error = self._pending.pop(key)
        try:
            on_error(message)
        finally:
            self._emit_idle()

    def _emit_idle(self) -> None:
        if not self._pending:
            self.idle.emit()
