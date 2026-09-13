"""Desktop UI widgets for the unified workflow screen."""

from __future__ import annotations

import html
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from PySide6.QtCore import QPropertyAnimation, Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QDragEnterEvent, QDropEvent, QKeyEvent
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QTableView,
    QVBoxLayout,
    QWidget,
)

from risforge.gui_animation import fade_in
from risforge.gui_models import WorkflowFilesModel
from risforge.gui_theme import active_palette
from risforge.gui_workers import DirectoryScanWorker
from risforge.pipeline import SUPPORTED_EXTENSIONS


def show_error_dialog(
    parent: QWidget | None,
    title: str,
    message: str,
    details: str = "",
) -> None:
    """Display an error dialog with optional technical details."""
    box = QMessageBox(parent)
    box.setIcon(QMessageBox.Icon.Critical)
    box.setWindowTitle("RisForge")
    box.setText(title)
    box.setInformativeText(message)
    if details:
        box.setDetailedText(details)
    box.setStandardButtons(QMessageBox.StandardButton.Ok)
    box.exec()


def confirm_aggregate_overwrite(
    parent: QWidget | None,
    existing_paths: list[Path],
) -> bool:
    """Prompt user once for all output files that already exist on disk."""
    if not existing_paths:
        return True

    file_list = "\n".join(f"• {p.name} ({p.parent})" for p in existing_paths[:8])
    if len(existing_paths) > 8:
        file_list += f"\n... and {len(existing_paths) - 8} more files"

    msg = (
        f"The following {len(existing_paths)} output file(s) already exist "
        f"and will be overwritten:\n\n{file_list}\n\nDo you want to proceed?"
    )
    result = QMessageBox.question(
        parent,
        "Confirm Overwrite",
        msg,
        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        QMessageBox.StandardButton.No,
    )
    return result == QMessageBox.StandardButton.Yes


class LogPanel(QPlainTextEdit):
    """Activity log viewer with timestamped, theme-colored messages in UTC."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("LogPanel")
        self.setReadOnly(True)
        self.setMaximumBlockCount(2000)

    def append_log(self, level: str, message: str) -> None:
        timestamp = datetime.now(timezone.utc).strftime("%H:%M:%S")
        safe_msg = html.escape(message)
        palette = active_palette()
        lvl = level.upper()

        if lvl == "WARNING":
            color = palette["warning"]
        elif lvl == "ERROR":
            color = palette["danger"]
        else:
            color = None

        line = f"{timestamp} UTC  {safe_msg}"
        if color:
            line = f'<span style="color:{color}; font-weight:600;">{line}</span>'

        self.appendHtml(line)
        self.verticalScrollBar().setValue(self.verticalScrollBar().maximum())


class _FilesTableView(QTableView):
    """Table view converting Delete and Backspace keys into removal requests."""

    remove_requested = Signal()

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
            self.remove_requested.emit()
            event.accept()
        else:
            super().keyPressEvent(event)


class FileTableWidget(QWidget):
    """Interactive files table with background folder scanning and drag-and-drop."""

    files_changed = Signal()

    def __init__(self, model: WorkflowFilesModel, parent=None) -> None:
        super().__init__(parent)
        self.model = model
        self.setAcceptDrops(True)

        self.model.rowsInserted.connect(lambda *_: self.files_changed.emit())
        self.model.rowsRemoved.connect(lambda *_: self.files_changed.emit())
        self.model.modelReset.connect(self.files_changed.emit)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        self.table = _FilesTableView()
        self.table.setModel(self.model)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.setAlternatingRowColors(True)
        self.table.horizontalHeader().setSectionResizeMode(
            0, QHeaderView.ResizeMode.Stretch
        )
        for i in (1, 2, 3):
            self.table.horizontalHeader().setSectionResizeMode(
                i, QHeaderView.ResizeMode.ResizeToContents
            )
        self.table.verticalHeader().setVisible(False)
        self.table.setMinimumHeight(150)
        self.table.remove_requested.connect(self._remove_selected)
        layout.addWidget(self.table)

        btn_row = QHBoxLayout()
        self.add_btn = QPushButton("Add Files...")
        self.add_btn.clicked.connect(self._add_files_dialog)

        self.add_folder_btn = QPushButton("Add Folder...")
        self.add_folder_btn.clicked.connect(self._add_folder_dialog)

        self.remove_btn = QPushButton("Remove Selected")
        self.remove_btn.clicked.connect(self._remove_selected)

        self.clear_btn = QPushButton("Clear All")
        self.clear_btn.clicked.connect(self.model.clear)

        btn_row.addWidget(self.add_btn)
        btn_row.addWidget(self.add_folder_btn)
        btn_row.addWidget(self.remove_btn)
        btn_row.addWidget(self.clear_btn)
        btn_row.addStretch(1)
        layout.addLayout(btn_row)

    def _add_files_dialog(self) -> None:
        filter_str = (
            "Supported Citations (*.ris *.nbib *.medline *.pubmed *.txt);;"
            "RIS Files (*.ris);;NBIB Files (*.nbib *.medline *.pubmed);;"
            "Text Files (*.txt);;All Files (*)"
        )
        paths, _ = QFileDialog.getOpenFileNames(
            self,
            "Select Citation Files",
            str(Path.home()),
            filter_str,
        )
        if paths:
            self.model.add_paths([Path(p).expanduser() for p in paths])

    def _add_folder_dialog(self) -> None:
        folder = QFileDialog.getExistingDirectory(
            self, "Select Folder", str(Path.home())
        )
        if folder:
            self._scan_folder_background(Path(folder).expanduser())

    def _scan_folder_background(self, folder: Path) -> None:
        worker = DirectoryScanWorker(folder)
        worker.signals.finished.connect(self._on_scan_finished)
        self.model.submit(worker)

    def _on_scan_finished(self, folder: Path, found: list[Path]) -> None:
        if found:
            self.model.add_paths(found)
        else:
            QMessageBox.information(
                self,
                "No Matching Files",
                f"No supported citation files found recursively in:\n{folder}",
            )

    def _remove_selected(self) -> None:
        rows = {idx.row() for idx in self.table.selectionModel().selectedRows()}
        self.model.remove_rows(list(rows))

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event: QDropEvent) -> None:
        for url in event.mimeData().urls():
            if not url.isLocalFile():
                continue
            path = Path(url.toLocalFile()).expanduser()
            if path.is_dir():
                self._scan_folder_background(path)
            elif path.suffix.lower() in SUPPORTED_EXTENSIONS:
                self.model.add_paths([path])
        event.acceptProposedAction()


class ResultsWidget(QGroupBox):
    """Results display card with buttons to open outputs and reports."""

    def __init__(self, title: str = "Workflow Results", parent=None) -> None:
        super().__init__(title, parent)
        self._output_dir: Path | None = None
        self._final_file: Path | None = None
        self._report_file: Path | None = None
        self._fade_anim: QPropertyAnimation | None = None

        layout = QVBoxLayout(self)
        self.summary_form = QFormLayout()
        layout.addLayout(self.summary_form)

        btn_row = QHBoxLayout()
        self.open_folder_btn = QPushButton("Open Output Folder")
        self.open_folder_btn.clicked.connect(self._open_folder)

        self.open_file_btn = QPushButton("Open Final File")
        self.open_file_btn.clicked.connect(self._open_file)

        self.open_report_btn = QPushButton("View Report")
        self.open_report_btn.clicked.connect(self._open_report)

        btn_row.addWidget(self.open_folder_btn)
        btn_row.addWidget(self.open_file_btn)
        btn_row.addWidget(self.open_report_btn)
        btn_row.addStretch(1)

        layout.addLayout(btn_row)
        self.setVisible(False)

    def set_results(
        self,
        stats: dict[str, Any],
        output_dir: Path,
        final_file: Path | None = None,
        report_file: Path | None = None,
        output_files: list[Path] | None = None,
    ) -> None:
        self._output_dir = output_dir
        self._final_file = final_file if final_file and final_file.exists() else None
        self._report_file = (
            report_file if report_file and report_file.exists() else None
        )

        while self.summary_form.rowCount() > 0:
            self.summary_form.removeRow(0)

        for key, val in stats.items():
            readable = key.replace("_", " ").title()
            val_str = f"{val:,}" if isinstance(val, int) else str(val)
            self.summary_form.addRow(QLabel(f"{readable}:"), QLabel(val_str))

        if output_files:
            names = ", ".join(f.name for f in output_files[:4])
            if len(output_files) > 4:
                names += f" and {len(output_files) - 4} more"
            self.summary_form.addRow(QLabel("Created Files:"), QLabel(names))

        self.open_file_btn.setVisible(self._final_file is not None)
        self.open_report_btn.setVisible(self._report_file is not None)
        self.setVisible(True)

        if self._fade_anim is not None:
            self._fade_anim.stop()
        self._fade_anim = fade_in(self)

    def _open_folder(self) -> None:
        if self._output_dir and self._output_dir.exists():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self._output_dir)))

    def _open_file(self) -> None:
        if self._final_file and self._final_file.exists():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self._final_file)))

    def _open_report(self) -> None:
        if self._report_file and self._report_file.exists():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self._report_file)))
