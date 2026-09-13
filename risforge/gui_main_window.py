"""Primary desktop window hosting the unified single-screen workflow."""

from __future__ import annotations

import logging
import os
import tempfile
from pathlib import Path

from PySide6.QtCore import QPropertyAnimation, QSettings, QThreadPool
from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import (
    QCheckBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from risforge.gui_animation import animate_height, animations_enabled
from risforge.gui_models import WorkflowFilesModel
from risforge.gui_widgets import (
    FileTableWidget,
    LogPanel,
    ResultsWidget,
    confirm_aggregate_overwrite,
    show_error_dialog,
)
from risforge.gui_workers import WorkflowWorker
from risforge.pipeline import (
    WorkflowConfig,
    WorkflowResult,
    detect_format,
    plan_workflow_outputs,
)

logger = logging.getLogger(__name__)

_LOG_PANEL_MIN_HEIGHT = 140
_UNCONSTRAINED_HEIGHT = 16777215


def _get_setting_bool(settings: QSettings, key: str, default: bool) -> bool:
    val = settings.value(key, default)
    if isinstance(val, bool):
        return val
    if isinstance(val, str):
        return val.strip().lower() in ("true", "1", "yes")
    if isinstance(val, (int, float)):
        return bool(val)
    return default


def format_planned_summary(
    files: list[Path],
    merge: bool,
    clean: bool,
    enrich: bool,
) -> str:
    """Produce a concise one-line description of the planned pipeline."""
    if not files:
        return "Add files to begin."

    n = len(files)
    file_word = "file" if n == 1 else "files"
    non_ris = sum(1 for f in files if detect_format(f) != "RIS")

    if not merge and not clean and not enrich:
        if non_ris > 0:
            return f"{non_ris} non-RIS {file_word} will be converted to RIS"
        return "Select at least one operation: Merge, Clean, or Enrich."

    if merge:
        steps = []
        if non_ris > 0:
            steps.append(f"{n} {file_word} ({non_ris} converted to RIS)")
        else:
            steps.append(f"{n} {file_word}")

        steps.append("merged")
        if clean:
            steps.append("cleaned")
        if enrich:
            steps.append("enriched")
        return " → ".join(steps)

    actions = []
    if non_ris > 0:
        actions.append("converted to RIS")
    if clean:
        actions.append("cleaned")
    if enrich:
        actions.append("enriched")

    if len(actions) == 1:
        desc = actions[0]
    elif len(actions) == 2:
        desc = f"{actions[0]} and {actions[1]}"
    else:
        desc = f"{actions[0]}, {actions[1]}, and {actions[2]}"

    return f"Each file will be {desc} separately ({n} total)"


class MainWindow(QMainWindow):
    """Single-screen desktop window for RisForge."""

    def __init__(
        self,
        parent: QWidget | None = None,
        settings: QSettings | None = None,
    ) -> None:
        super().__init__(parent)

        self.setWindowTitle("RisForge - Bibliographic Manager")
        self.setMinimumSize(820, 640)
        self.resize(820, 700)

        if settings is not None:
            self.settings = settings
        elif "PYTEST_CURRENT_TEST" in os.environ:
            test_ini = Path(tempfile.gettempdir()) / f"risforge_test_{os.getpid()}.ini"
            self.settings = QSettings(str(test_ini), QSettings.Format.IniFormat)
            self.settings.clear()
        else:
            self.settings = QSettings("Amyr", "RisForge")

        self.thread_pool = QThreadPool.globalInstance()
        self.worker: WorkflowWorker | None = None
        self._log_anim: QPropertyAnimation | None = None
        self._workflow_running = False

        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        self.setCentralWidget(scroll)

        container = QWidget()
        scroll.setWidget(container)

        self.root_layout = QVBoxLayout(container)
        self.root_layout.setContentsMargins(18, 18, 18, 18)
        self.root_layout.setSpacing(14)

        self._build_header()
        self._build_input_section()
        self._build_operations_section()
        self._build_destination_section()
        self._build_execution_section()
        self._build_log_section()

        self.results_panel = ResultsWidget()
        self.root_layout.addWidget(self.results_panel)
        self.root_layout.addStretch(1)

        self._validate_and_summarize()

    def _build_header(self) -> None:
        title = QLabel("RisForge")
        title.setObjectName("HeaderTitle")

        desc = QLabel(
            "Unified workflow to merge, clean, convert, and enrich bibliographic "
            "records without metadata loss."
        )
        desc.setObjectName("HeaderSubtitle")

        self.root_layout.addWidget(title)
        self.root_layout.addWidget(desc)

    def _build_input_section(self) -> None:
        self.input_box = QGroupBox("1. Input Files")
        layout = QVBoxLayout(self.input_box)

        self.model = WorkflowFilesModel(self, thread_pool=self.thread_pool)
        self.file_widget = FileTableWidget(self.model, self)
        self.file_widget.files_changed.connect(self._validate_and_summarize)

        layout.addWidget(self.file_widget)
        self.root_layout.addWidget(self.input_box)

    def _build_operations_section(self) -> None:
        self.ops_box = QGroupBox("2. Operations")
        layout = QVBoxLayout(self.ops_box)

        check_row = QHBoxLayout()
        self.merge_cb = QCheckBox("Merge files")
        self.clean_cb = QCheckBox("Clean & deduplicate")
        self.enrich_cb = QCheckBox("Enrich metadata")

        self.merge_cb.setChecked(_get_setting_bool(self.settings, "merge", True))
        self.clean_cb.setChecked(_get_setting_bool(self.settings, "clean", True))
        self.enrich_cb.setChecked(_get_setting_bool(self.settings, "enrich", False))

        self.merge_cb.toggled.connect(self._validate_and_summarize)
        self.clean_cb.toggled.connect(self._validate_and_summarize)
        self.enrich_cb.toggled.connect(self._on_enrich_toggled)

        check_row.addWidget(self.merge_cb)
        check_row.addWidget(self.clean_cb)
        check_row.addWidget(self.enrich_cb)
        check_row.addStretch(1)
        layout.addLayout(check_row)

        self.plan_summary_label = QLabel("")
        self.plan_summary_label.setObjectName("PlanSummary")
        self.plan_summary_label.setWordWrap(True)
        layout.addWidget(self.plan_summary_label)

        self.email_container = QWidget()
        email_form = QFormLayout(self.email_container)
        email_form.setContentsMargins(0, 4, 0, 0)

        self.email_edit = QLineEdit()
        self.email_edit.setPlaceholderText("researcher@institution.edu")
        self.email_edit.setText(str(self.settings.value("email", "") or ""))
        self.email_edit.textChanged.connect(self._validate_and_summarize)
        email_form.addRow("Contact Email *:", self.email_edit)

        email_hint = QLabel(
            "Required by Crossref, OpenAlex, and Unpaywall polite pools."
        )
        email_hint.setObjectName("HelperText")
        email_form.addRow("", email_hint)

        self.delay_spin = QDoubleSpinBox()
        self.delay_spin.setRange(0.0, 3.0)
        self.delay_spin.setSingleStep(0.05)
        try:
            delay_val = float(self.settings.value("delay", 0.1))
        except (ValueError, TypeError):
            delay_val = 0.1
        self.delay_spin.setValue(delay_val)
        self.delay_spin.setSuffix(" s")
        email_form.addRow("Request Delay:", self.delay_spin)

        enrich_on = self.enrich_cb.isChecked()
        self.email_edit.setEnabled(enrich_on)
        self.delay_spin.setEnabled(enrich_on)

        layout.addWidget(self.email_container)
        self.root_layout.addWidget(self.ops_box)

    def _build_destination_section(self) -> None:
        self.dest_box = QGroupBox("3. Destination")
        layout = QVBoxLayout(self.dest_box)
        form = QFormLayout()

        default_out = str(Path.home() / "risforge-output")
        saved_out = self.settings.value("output_dir", default_out)
        self.output_dir_edit = QLineEdit(str(saved_out) if saved_out else default_out)
        self.output_dir_edit.textChanged.connect(self._validate_and_summarize)

        self._browse_btn = QPushButton("Browse...")
        self._browse_btn.clicked.connect(self._browse_output_dir)

        dir_row = QHBoxLayout()
        dir_row.addWidget(self.output_dir_edit, stretch=1)
        dir_row.addWidget(self._browse_btn)
        form.addRow("Output Directory:", dir_row)

        dest_hint = QLabel(
            "Output filenames are generated automatically. "
            "Original input files are never overwritten."
        )
        dest_hint.setObjectName("HelperText")
        form.addRow("", dest_hint)

        layout.addLayout(form)
        self.root_layout.addWidget(self.dest_box)

    def _build_execution_section(self) -> None:
        self.validation_label = QLabel("")
        self.validation_label.setObjectName("ValidationWarning")
        self.validation_label.setVisible(False)
        self.root_layout.addWidget(self.validation_label)

        action_row = QHBoxLayout()
        self.status_label = QLabel("")
        self.status_label.setObjectName("MutedLabel")

        self.run_button = QPushButton("Run Workflow")
        self.run_button.setObjectName("PrimaryButton")
        self.run_button.setEnabled(False)
        self.run_button.clicked.connect(self.execute_workflow)

        self.stop_button = QPushButton("Stop")
        self.stop_button.setObjectName("StopButton")
        self.stop_button.setEnabled(False)
        self.stop_button.clicked.connect(self._on_stop_clicked)

        action_row.addWidget(self.status_label)
        action_row.addStretch(1)
        action_row.addWidget(self.run_button)
        action_row.addWidget(self.stop_button)
        self.root_layout.addLayout(action_row)

        self.progress_bar = QProgressBar()
        self.progress_bar.setVisible(False)
        self.root_layout.addWidget(self.progress_bar)

    def _build_log_section(self) -> None:
        self.log_toggle = QToolButton()
        self.log_toggle.setText("Show Activity Log \u25be")
        self.log_toggle.setCheckable(True)
        self.log_toggle.toggled.connect(self._toggle_log)
        self.root_layout.addWidget(self.log_toggle)

        self.log_panel = LogPanel()
        self.log_panel.setVisible(False)
        self.log_panel.setMinimumHeight(_LOG_PANEL_MIN_HEIGHT)
        self.root_layout.addWidget(self.log_panel)

    def _set_workflow_running(self, running: bool) -> None:
        self._workflow_running = running

        self.file_widget.setEnabled(not running)
        self.merge_cb.setEnabled(not running)
        self.clean_cb.setEnabled(not running)
        self.enrich_cb.setEnabled(not running)

        enrich_active = not running and self.enrich_cb.isChecked()
        self.email_edit.setEnabled(enrich_active)
        self.delay_spin.setEnabled(enrich_active)

        self.output_dir_edit.setEnabled(not running)
        self._browse_btn.setEnabled(not running)
        self.stop_button.setEnabled(running)

        if running:
            self.run_button.setEnabled(False)
        else:
            self._validate_and_summarize()

    def _on_stop_clicked(self) -> None:
        if self.worker is not None:
            self.stop_button.setEnabled(False)
            self.status_label.setText("Cancelling workflow...")
            self.worker.cancel()

    def _browse_output_dir(self) -> None:
        folder = QFileDialog.getExistingDirectory(
            self, "Select Output Directory", self.output_dir_edit.text()
        )
        if folder:
            self.output_dir_edit.setText(folder)

    def _toggle_log(self, checked: bool) -> None:
        self.log_toggle.setText(
            "Hide Activity Log \u25b4" if checked else "Show Activity Log \u25be"
        )
        self._animate_log_panel(checked)

    def _animate_log_panel(self, expand: bool) -> None:
        panel = self.log_panel

        if self._log_anim is not None:
            self._log_anim.stop()
            self._log_anim = None

        if not animations_enabled():
            panel.setMinimumHeight(_LOG_PANEL_MIN_HEIGHT)
            panel.setMaximumHeight(_UNCONSTRAINED_HEIGHT)
            panel.setVisible(expand)
            return

        if expand:
            target = max(panel.sizeHint().height(), _LOG_PANEL_MIN_HEIGHT)
            panel.setMinimumHeight(0)
            panel.setMaximumHeight(0)
            panel.setVisible(True)
            self._log_anim = animate_height(
                panel, 0, target, on_finished=self._on_log_expanded
            )
        else:
            panel.setMinimumHeight(0)
            self._log_anim = animate_height(
                panel, panel.height(), 0, on_finished=self._on_log_collapsed
            )

    def _on_log_expanded(self) -> None:
        self._log_anim = None
        self.log_panel.setMinimumHeight(_LOG_PANEL_MIN_HEIGHT)
        self.log_panel.setMaximumHeight(_UNCONSTRAINED_HEIGHT)

    def _on_log_collapsed(self) -> None:
        self._log_anim = None
        self.log_panel.setVisible(False)
        self.log_panel.setMinimumHeight(_LOG_PANEL_MIN_HEIGHT)
        self.log_panel.setMaximumHeight(_UNCONSTRAINED_HEIGHT)

    def _on_enrich_toggled(self, checked: bool) -> None:
        active = checked and not self._workflow_running
        self.email_edit.setEnabled(active)
        self.delay_spin.setEnabled(active)
        self._validate_and_summarize()

    def _cleanup_worker(self) -> None:
        worker = self.sender()

        if self._workflow_running:
            self.progress_bar.setVisible(False)
            self.status_label.setText("Workflow cancelled by user.")
            self.log_panel.append_log("WARNING", "Workflow was cancelled by the user.")
            self._set_workflow_running(False)

        if worker is self.worker:
            self.worker = None

        if worker is not None:
            worker.deleteLater()

    def _validate_and_summarize(self) -> None:
        paths = self.model.paths()
        merge = self.merge_cb.isChecked()
        clean = self.clean_cb.isChecked()
        enrich = self.enrich_cb.isChecked()

        self.plan_summary_label.setText(
            format_planned_summary(paths, merge, clean, enrich)
        )

        if not paths:
            self._set_validation("Please add one or more citation files or a folder.")
            return

        has_non_ris = any(detect_format(p) != "RIS" for p in paths)
        if not merge and not clean and not enrich and not has_non_ris:
            self._set_validation(
                "Select at least one operation: Merge, Clean, or Enrich."
            )
            return

        if enrich:
            email = self.email_edit.text().strip()
            if not email or "@" not in email or "." not in email.split("@")[-1]:
                self._set_validation(
                    "A valid contact email is required for enrichment polite pools."
                )
                return

        if not self.output_dir_edit.text().strip():
            self._set_validation("Please choose an output directory.")
            return

        self._set_validation(None)

    def _set_validation(self, message: str | None) -> None:
        if message:
            self.validation_label.setText(message)
            self.validation_label.setVisible(True)
            self.run_button.setEnabled(False)
        else:
            self.validation_label.setVisible(False)
            self.run_button.setEnabled(not self._workflow_running)

    def get_output_dir(self) -> Path:
        raw = self.output_dir_edit.text().strip() or str(
            Path.home() / "risforge-output"
        )
        path = Path(raw).expanduser()
        path.mkdir(parents=True, exist_ok=True)
        return path

    def execute_workflow(self) -> None:
        paths = self.model.paths()
        out_dir = self.get_output_dir()
        enrich = self.enrich_cb.isChecked()

        config = WorkflowConfig(
            input_paths=paths,
            output_dir=out_dir,
            merge=self.merge_cb.isChecked(),
            clean=self.clean_cb.isChecked(),
            enrich=enrich,
            email=self.email_edit.text().strip() if enrich else "",
            request_delay=self.delay_spin.value() if enrich else 0.1,
        )

        planned_files = plan_workflow_outputs(config)
        existing = [p for p in planned_files if p.exists()]

        if existing and not confirm_aggregate_overwrite(self, existing):
            return

        self._set_workflow_running(True)
        self.progress_bar.setVisible(True)
        self.progress_bar.setRange(0, 0)
        self.results_panel.setVisible(False)
        self.log_panel.clear()
        self.status_label.setText("Running workflow...")

        self.worker = WorkflowWorker(config, self)
        self.worker.finished.connect(self._cleanup_worker)
        self.worker.log_message.connect(self.log_panel.append_log)
        self.worker.stage_changed.connect(
            lambda _stg, msg: self.status_label.setText(msg)
        )
        self.worker.progress_updated.connect(self._on_progress)
        self.worker.finished_ok.connect(self._on_finished)
        self.worker.error_occurred.connect(self._on_error)
        self.worker.start()

    def _on_progress(self, current: int, total: int) -> None:
        if total > 0:
            self.progress_bar.setRange(0, total)
            self.progress_bar.setValue(current)

    def _on_finished(self, result: WorkflowResult) -> None:
        self.progress_bar.setVisible(False)
        self._set_workflow_running(False)
        self.status_label.setText("Workflow completed successfully.")

        stats = {
            "input_files": result.input_file_count,
            "records_parsed": result.records_parsed,
            "records_converted": result.records_converted,
            "records_merged": result.records_merged,
            "records_cleaned": result.records_cleaned,
            "records_enriched": result.records_enriched,
            "records_failed": result.records_failed,
            "records_skipped": result.records_skipped,
            "malformed_blocks": result.malformed_blocks,
        }

        self.results_panel.set_results(
            stats=stats,
            output_dir=self.get_output_dir(),
            final_file=result.primary_output_file,
            report_file=result.run_report_path,
            output_files=result.output_files,
        )

    def _on_error(self, name: str, msg: str, details: str) -> None:
        self.progress_bar.setVisible(False)
        self._set_workflow_running(False)
        self.status_label.setText("Workflow failed.")
        show_error_dialog(self, f"Operation Failed ({name})", msg, details)

    def closeEvent(self, event: QCloseEvent) -> None:
        self.settings.setValue("merge", self.merge_cb.isChecked())
        self.settings.setValue("clean", self.clean_cb.isChecked())
        self.settings.setValue("enrich", self.enrich_cb.isChecked())
        self.settings.setValue("email", self.email_edit.text().strip())
        self.settings.setValue("delay", self.delay_spin.value())
        self.settings.setValue("output_dir", self.output_dir_edit.text().strip())
        self.settings.sync()

        worker = self.worker

        if worker is not None:
            try:
                running = worker.isRunning()
            except RuntimeError:
                self.worker = None
                running = False

            if running:
                reply = QMessageBox.warning(
                    self,
                    "Workflow in Progress",
                    "A workflow is currently running. Closing RisForge will "
                    "stop the process. Are you sure you want to exit?",
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.No,
                )

                if reply == QMessageBox.StandardButton.Yes:
                    worker.cancel()
                    if not worker.wait(15000):
                        logger.warning(
                            "Workflow worker did not stop within 15 seconds; "
                            "forcing close."
                        )
                    event.accept()
                else:
                    event.ignore()
                    return

        super().closeEvent(event)
