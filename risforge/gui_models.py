"""Data models for desktop GUI file lists."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from PySide6.QtCore import QAbstractTableModel, QModelIndex, QRunnable, Qt, QThreadPool

from risforge.gui_workers import RecordCounter
from risforge.pipeline import detect_format


@dataclass
class InputFileEntry:
    """A row in the unified input files table."""

    path: Path
    detected_format: str = "RIS"
    record_count: int | None = None
    status: str = "Ready"
    error_message: str | None = None


class WorkflowFilesModel(QAbstractTableModel):
    """Unified table model: File | Format | Records | Status."""

    COLUMNS = ("File", "Format", "Records", "Status")

    def __init__(self, parent=None, thread_pool: QThreadPool | None = None) -> None:
        super().__init__(parent)
        self._entries: list[InputFileEntry] = []
        self._thread_pool = thread_pool or QThreadPool.globalInstance()

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:  # noqa: B008
        return 0 if parent.isValid() else len(self._entries)

    def columnCount(self, parent: QModelIndex = QModelIndex()) -> int:  # noqa: B008
        return 0 if parent.isValid() else len(self.COLUMNS)

    def headerData(
        self,
        section: int,
        orientation: Qt.Orientation,
        role: int = Qt.ItemDataRole.DisplayRole,
    ) -> Any:
        if (
            orientation == Qt.Orientation.Horizontal
            and role == Qt.ItemDataRole.DisplayRole
        ):
            return self.COLUMNS[section]
        return None

    def flags(self, index: QModelIndex) -> Qt.ItemFlags:
        if not index.isValid():
            return Qt.ItemFlag.NoItemFlags
        return Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole) -> Any:
        if not index.isValid() or not (0 <= index.row() < len(self._entries)):
            return None

        entry = self._entries[index.row()]
        col = index.column()

        if role == Qt.ItemDataRole.DisplayRole:
            if col == 0:
                return entry.path.name
            if col == 1:
                return entry.detected_format
            if col == 2:
                if entry.detected_format != "RIS":
                    return "—"
                return (
                    "..." if entry.record_count is None else f"{entry.record_count:,}"
                )
            if col == 3:
                return entry.status

        if role == Qt.ItemDataRole.ToolTipRole:
            if col == 0:
                return str(entry.path)
            if col == 3 and entry.error_message:
                return entry.error_message

        if role == Qt.ItemDataRole.TextAlignmentRole and col == 2:
            return Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter

        return None

    def paths(self) -> list[Path]:
        return [entry.path for entry in self._entries]

    def is_present(self, path: Path) -> bool:
        resolved = path.resolve()
        return any(entry.path.resolve() == resolved for entry in self._entries)

    def submit(self, runnable: QRunnable) -> None:
        """Schedule a background task on the thread pool."""
        self._thread_pool.start(runnable)

    def add_paths(self, paths: list[Path]) -> list[Path]:
        added: list[Path] = []
        new_entries: list[InputFileEntry] = []

        for path in paths:
            if self.is_present(path):
                continue

            fmt = detect_format(path)
            status = "Counting..." if fmt == "RIS" else "Ready"
            new_entries.append(
                InputFileEntry(path=path, detected_format=fmt, status=status)
            )
            added.append(path)

        if new_entries:
            start = len(self._entries)
            self.beginInsertRows(QModelIndex(), start, start + len(new_entries) - 1)
            self._entries.extend(new_entries)
            self.endInsertRows()

            for entry in new_entries:
                if entry.detected_format == "RIS":
                    counter = RecordCounter(entry.path)
                    counter.signals.finished.connect(self.set_record_count)
                    counter.signals.failed.connect(self.set_error)
                    self.submit(counter)

        return added

    def remove_rows(self, rows: list[int]) -> None:
        for row in sorted(set(rows), reverse=True):
            if 0 <= row < len(self._entries):
                self.beginRemoveRows(QModelIndex(), row, row)
                del self._entries[row]
                self.endRemoveRows()

    def clear(self) -> None:
        if not self._entries:
            return
        self.beginResetModel()
        self._entries.clear()
        self.endResetModel()

    def set_record_count(self, path: Path, count: int) -> None:
        self._update_entry(path, record_count=count, status="Ready", error_message=None)

    def set_error(self, path: Path, error_message: str) -> None:
        self._update_entry(
            path, record_count=None, status="Error", error_message=error_message
        )

    def _update_entry(self, path: Path, **kwargs) -> None:
        resolved = path.resolve()
        for row, entry in enumerate(self._entries):
            if entry.path.resolve() == resolved:
                for k, v in kwargs.items():
                    setattr(entry, k, v)
                self.dataChanged.emit(
                    self.index(row, 0), self.index(row, len(self.COLUMNS) - 1)
                )
                break
