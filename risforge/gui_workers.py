"""Background worker threads for non-blocking asynchronous execution."""

from __future__ import annotations

import logging
import threading
import traceback
from pathlib import Path

from PySide6.QtCore import QObject, QRunnable, QThread, Signal

from risforge.cleaning import parse_ris_records
from risforge.pipeline import (
    WorkflowConfig,
    WorkflowResult,
    run_workflow,
    scan_directory_for_inputs,
)


class _CounterSignals(QObject):
    finished = Signal(Path, int)
    failed = Signal(Path, str)


class RecordCounter(QRunnable):
    """Background record counter for added RIS files."""

    def __init__(self, path: Path) -> None:
        super().__init__()
        self._path = path
        self.signals = _CounterSignals()

    def run(self) -> None:
        try:
            records, _errors = parse_ris_records(self._path)
            self.signals.finished.emit(self._path, len(records))
        except Exception as error:  # noqa: BLE001
            self.signals.failed.emit(self._path, str(error))


class _ScanSignals(QObject):
    finished = Signal(Path, list)


class DirectoryScanWorker(QRunnable):
    """Background scanner for directory imports and drag-and-drop."""

    def __init__(self, directory: Path, exclude_dirs: list[Path] | None = None) -> None:
        super().__init__()
        self._directory = directory
        self._exclude_dirs = exclude_dirs or []
        self.signals = _ScanSignals()

    def run(self) -> None:
        found = scan_directory_for_inputs(self._directory, self._exclude_dirs)
        self.signals.finished.emit(self._directory, found)


class _LogBridge(logging.Handler):
    """Forwards logging events to a Qt signal."""

    def __init__(self, log_signal: Signal) -> None:
        super().__init__(level=logging.INFO)
        self._signal = log_signal

    def emit(self, record: logging.LogRecord) -> None:
        try:
            lvl = "INFO"
            if record.levelno >= logging.ERROR:
                lvl = "ERROR"
            elif record.levelno >= logging.WARNING:
                lvl = "WARNING"

            self._signal.emit(lvl, record.getMessage())
        except Exception:  # noqa: BLE001
            self.handleError(record)


class WorkflowWorker(QThread):
    """Background execution thread running the complete RisForge workflow."""

    stage_changed = Signal(str, str)
    progress_updated = Signal(int, int)
    log_message = Signal(str, str)
    finished_ok = Signal(WorkflowResult)
    error_occurred = Signal(str, str, str)

    def __init__(self, config: WorkflowConfig, parent=None) -> None:
        super().__init__(parent)
        self.config = config
        self._cancel_event = threading.Event()

    def cancel(self) -> None:
        """Signal cooperative cancellation to the workflow worker."""
        self._cancel_event.set()

    def run(self) -> None:
        logger = logging.getLogger("risforge")
        previous_level = logger.level
        bridge = _LogBridge(self.log_message)

        logger.addHandler(bridge)
        logger.setLevel(logging.INFO)

        try:
            result = run_workflow(
                self.config,
                on_stage=lambda stg, msg: self.stage_changed.emit(stg, msg),
                on_progress=lambda cur, tot: self.progress_updated.emit(cur, tot),
                on_log=lambda lvl, msg: self.log_message.emit(lvl, msg),
                cancel_event=self._cancel_event,
            )

            if not self._cancel_event.is_set():
                self.finished_ok.emit(result)

        except Exception as error:  # noqa: BLE001
            if not self._cancel_event.is_set():
                self.error_occurred.emit(
                    type(error).__name__,
                    str(error),
                    traceback.format_exc(),
                )

        finally:
            logger.removeHandler(bridge)
            logger.setLevel(previous_level)
