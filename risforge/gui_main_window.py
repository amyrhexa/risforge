"""Primary desktop window hosting the unified single-screen workflow."""

from __future__ import annotations

import logging
from pathlib import Path

from PySide6.QtCore import QPropertyAnimation, QSettings, QThreadPool, QUrl
from PySide6.QtGui import QCloseEvent, QDesktopServices, QKeySequence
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

from risforge._version import __version__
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
    export: bool = False,
) -> str:
    """Describe in plain words what is about to happen."""
    if not files:
        return "Add some files to get started."

    n = len(files)
    file_word = "file" if n == 1 else "files"
    non_ris = sum(1 for f in files if detect_format(f) != "RIS")

    if not (merge or clean or enrich or export):
        if non_ris > 0:
            word = "file" if non_ris == 1 else "files"
            return f"{non_ris} non-RIS {word} will be converted to RIS."
        return "Pick at least one thing to do in step 2."

    if merge:
        steps = [f"{n} {file_word} combined"]
        if non_ris > 0:
            steps[0] += f" ({non_ris} converted to RIS first)"
        if clean:
            steps.append("duplicates removed")
        if enrich:
            steps.append("missing details filled in")
        if export:
            steps.append("exported to Excel")
        return " → ".join(steps)

    actions = []
    if non_ris > 0:
        actions.append("converted to RIS")
    if clean:
        actions.append("cleaned")
    if enrich:
        actions.append("enriched")
    if export:
        actions.append("exported to Excel")

    desc = ", ".join(actions[:-1]) + (" and " if len(actions) > 1 else "")
    desc += actions[-1]
    return f"Each of your {n} {file_word} will be {desc} on its own."


_HOW_IT_WORKS = (
    "<b>1. Add your files</b><br>Drop in .ris, .nbib (PubMed) or .txt citation "
    "files, or a whole folder.<br><br>"
    "<b>2. Choose what to do</b><br>"
    "• <i>Combine</i> puts everything into one file.<br>"
    "• <i>Remove duplicates</i> merges repeated articles without losing details.<br>"
    "• <i>Fill in missing details</i> looks up abstracts, journals, keywords and "
    "PDF links online.<br>"
    "• <i>Export to Excel</i> makes a tidy table with an Article ID, title, first "
    "author, year, journal and more.<br><br>"
    "<b>3. Choose where to save</b><br>Your original files are never changed."
)


class MainWindow(QMainWindow):
    """Single-screen desktop window for RisForge."""

    def __init__(
        self,
        parent: QWidget | None = None,
        settings: QSettings | None = None,
    ) -> None:
        super().__init__(parent)

        self.setWindowTitle("RisForge – Citation Toolkit")
        self.setMinimumSize(820, 640)
        self.resize(820, 700)

        self.settings = settings or QSettings("Amyr", "RisForge")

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

        self._build_menu()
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
        title = QLabel("RisForge  ·  Citation Toolkit")
        title.setObjectName("HeaderTitle")

        desc = QLabel(
            "Combine, tidy up and enrich your reference files, then export them "
            "to Excel. Your original files are never changed."
        )
        desc.setObjectName("HeaderSubtitle")

        self.root_layout.addWidget(title)
        self.root_layout.addWidget(desc)

    def _build_input_section(self) -> None:
        self.input_box = QGroupBox("Step 1  ·  Add your files")
        layout = QVBoxLayout(self.input_box)

        self.model = WorkflowFilesModel(self, thread_pool=self.thread_pool)
        self.file_widget = FileTableWidget(
            self.model, self, exclude_dirs_provider=self._output_dirs_to_skip
        )
        self.file_widget.files_changed.connect(self._validate_and_summarize)

        layout.addWidget(self.file_widget)
        self.root_layout.addWidget(self.input_box)

    def _build_operations_section(self) -> None:
        self.ops_box = QGroupBox("Step 2  ·  Choose what to do")
        layout = QVBoxLayout(self.ops_box)

        check_row = QHBoxLayout()
        self.merge_cb = QCheckBox("Combine files into one")
        self.clean_cb = QCheckBox("Remove duplicates")
        self.enrich_cb = QCheckBox("Fill in missing details")
        self.export_cb = QCheckBox("Export to Excel")
        self.merge_cb.setToolTip(
            "Put the records of all your files into a single file."
        )
        self.clean_cb.setToolTip(
            "Find the same article listed more than once and keep one complete copy."
        )
        self.enrich_cb.setToolTip(
            "Look up missing abstracts, journals, keywords and PDF links online."
        )
        self.export_cb.setToolTip(
            "Create an .xlsx table: Article ID, title, first author, year, journal and more."
        )

        self.merge_cb.setChecked(_get_setting_bool(self.settings, "merge", True))
        self.clean_cb.setChecked(_get_setting_bool(self.settings, "clean", True))
        self.enrich_cb.setChecked(_get_setting_bool(self.settings, "enrich", False))
        self.export_cb.setChecked(_get_setting_bool(self.settings, "export", False))

        self.merge_cb.toggled.connect(self._validate_and_summarize)
        self.clean_cb.toggled.connect(self._validate_and_summarize)
        self.export_cb.toggled.connect(self._validate_and_summarize)
        self.enrich_cb.toggled.connect(self._on_enrich_toggled)

        check_row.addWidget(self.merge_cb)
        check_row.addWidget(self.clean_cb)
        check_row.addWidget(self.enrich_cb)
        check_row.addWidget(self.export_cb)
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
        self.email_edit.setPlaceholderText("you@university.edu")
        self.email_edit.setText(str(self.settings.value("email", "") or ""))
        self.email_edit.textChanged.connect(self._validate_and_summarize)
        email_form.addRow("Your email:", self.email_edit)

        email_hint = QLabel(
            "Needed to look things up online. It is only sent to Crossref, OpenAlex "
            "and Unpaywall, which ask for it to give you faster service."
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
        email_form.addRow("Pause between lookups:", self.delay_spin)

        enrich_on = self.enrich_cb.isChecked()
        self.email_edit.setEnabled(enrich_on)
        self.delay_spin.setEnabled(enrich_on)

        layout.addWidget(self.email_container)
        self.root_layout.addWidget(self.ops_box)

    def _build_destination_section(self) -> None:
        self.dest_box = QGroupBox("Step 3  ·  Choose where to save")
        layout = QVBoxLayout(self.dest_box)
        form = QFormLayout()

        default_out = str(Path.home() / "risforge-output")
        saved_out = self.settings.value("output_dir", default_out)
        self.output_dir_edit = QLineEdit(str(saved_out) if saved_out else default_out)
        self.output_dir_edit.textChanged.connect(self._validate_and_summarize)

        self._browse_btn = QPushButton("Browse…")
        self._browse_btn.clicked.connect(self._browse_output_dir)

        dir_row = QHBoxLayout()
        dir_row.addWidget(self.output_dir_edit, stretch=1)
        dir_row.addWidget(self._browse_btn)
        form.addRow("Save to:", dir_row)

        dest_hint = QLabel(
            "File names are chosen for you. Your original files are never replaced."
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

        self.run_button = QPushButton("Start")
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
        self.log_toggle.setText("Show details \u25be")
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
        self.export_cb.setEnabled(not running)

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
            self.status_label.setText("Stopping…")
            self.worker.cancel()

    def _browse_output_dir(self) -> None:
        folder = QFileDialog.getExistingDirectory(
            self, "Choose where to save your files", self.output_dir_edit.text()
        )
        if folder:
            self.output_dir_edit.setText(folder)

    def _toggle_log(self, checked: bool) -> None:
        self.log_toggle.setText(
            "Hide details \u25b4" if checked else "Show details \u25be"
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
            self.status_label.setText("Stopped. Unfinished files were not saved.")
            self.log_panel.append_log("WARNING", "You stopped the workflow.")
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

        export = self.export_cb.isChecked()
        self.plan_summary_label.setText(
            format_planned_summary(paths, merge, clean, enrich, export)
        )

        if not paths:
            self._set_validation(
                "Add one or more citation files, or a folder, to begin."
            )
            return

        has_non_ris = any(detect_format(p) != "RIS" for p in paths)
        if not (merge or clean or enrich or export or has_non_ris):
            self._set_validation("Tick at least one thing to do in step 2.")
            return

        if enrich:
            email = self.email_edit.text().strip()
            if not email or "@" not in email or "." not in email.split("@")[-1]:
                self._set_validation(
                    "Please enter your email address so details can be looked up online."
                )
                return

        if not self.output_dir_edit.text().strip():
            self._set_validation("Please choose where to save your files.")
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
            export_excel=self.export_cb.isChecked(),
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
        self.status_label.setText("Working on it…")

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

        if result.file_failures:
            count = len(result.file_failures)
            self.status_label.setText(
                f"Done, but {count} file(s) couldn't be processed. "
                "Open “Show details” to see why."
            )
            self.log_toggle.setChecked(True)
        else:
            self.status_label.setText("All done! Your files are ready.")

        stats = {
            "Files processed": result.input_file_count,
            "Records read": result.records_parsed,
            "Records converted": result.records_converted,
            "Records combined": result.records_merged,
            "Records after removing duplicates": result.records_cleaned,
            "Records filled in": result.records_enriched,
            "Records not found online": result.records_failed,
            "Records skipped": result.records_skipped,
            "Damaged entries skipped": result.malformed_blocks,
            "Articles in Excel table": result.records_exported,
        }
        stats = {k: v for k, v in stats.items() if v or k == "Files processed"}

        self.results_panel.set_results(
            stats=stats,
            output_dir=self.get_output_dir(),
            final_file=result.primary_output_file,
            report_file=result.run_report_path,
            output_files=result.output_files + result.excel_files,
            excel_file=result.excel_files[-1] if result.excel_files else None,
        )

    def _on_error(self, name: str, msg: str, details: str) -> None:
        self.progress_bar.setVisible(False)
        self._set_workflow_running(False)
        self.status_label.setText("Something went wrong.")
        show_error_dialog(self, "Sorry, that didn't work", msg, details)

    def _output_dirs_to_skip(self) -> list[Path]:
        raw = self.output_dir_edit.text().strip()
        return [Path(raw).expanduser()] if raw else []

    def _build_menu(self) -> None:
        bar = self.menuBar()

        file_menu = bar.addMenu("&File")
        file_menu.addAction("Add &Files…", lambda: self.file_widget.add_files_dialog())
        file_menu.addAction(
            "Add Fo&lder…", lambda: self.file_widget.add_folder_dialog()
        )
        file_menu.addSeparator()
        file_menu.addAction("&Open Output Folder", self._open_output_folder)
        file_menu.addSeparator()
        quit_action = file_menu.addAction("&Quit", self.close)
        quit_action.setShortcut(QKeySequence.StandardKey.Quit)

        help_menu = bar.addMenu("&Help")
        help_menu.addAction("&How it works", self._show_help)
        help_menu.addAction("&About RisForge", self._show_about)

    def _open_output_folder(self) -> None:
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.get_output_dir())))

    def _show_help(self) -> None:
        QMessageBox.information(self, "How RisForge works", _HOW_IT_WORKS)

    def _show_about(self) -> None:
        QMessageBox.about(
            self,
            "About RisForge",
            f"<b>RisForge {__version__}</b><br>Combine, clean, convert and enrich "
            "citation files, then export them to Excel.<br><br>MIT licence.",
        )

    def closeEvent(self, event: QCloseEvent) -> None:
        self.settings.setValue("merge", self.merge_cb.isChecked())
        self.settings.setValue("clean", self.clean_cb.isChecked())
        self.settings.setValue("enrich", self.enrich_cb.isChecked())
        self.settings.setValue("export", self.export_cb.isChecked())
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
                    "Still working",
                    "RisForge is still processing your files. If you close it now, "
                    "the work in progress will be lost. Close anyway?",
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
