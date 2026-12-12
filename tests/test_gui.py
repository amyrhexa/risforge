from __future__ import annotations

from PySide6.QtWidgets import QMessageBox, QTabWidget

from risforge.gui_animation import animations_enabled, set_animations_enabled
from risforge.gui_main_window import MainWindow
from risforge.gui_widgets import confirm_aggregate_overwrite


def test_single_screen_initialization(qtbot) -> None:
    window = MainWindow()
    qtbot.addWidget(window)

    assert window.windowTitle().startswith("RisForge")
    assert not hasattr(window, "tabs")
    assert window.findChildren(QTabWidget) == []

    assert window.merge_cb is not None
    assert window.clean_cb is not None
    assert window.enrich_cb is not None
    assert window.export_cb is not None
    assert window.run_button is not None
    assert not window.run_button.isEnabled()


def test_run_button_validation_flow(qtbot, sample_ris_path) -> None:
    window = MainWindow()
    qtbot.addWidget(window)
    window.show()

    # Initially disabled
    assert not window.run_button.isEnabled()

    # Add file: Merge + Clean are checked by default -> Enabled!
    window.model.add_paths([sample_ris_path])
    assert window.run_button.isEnabled()

    # Uncheck operations with only RIS files -> Disabled
    window.merge_cb.setChecked(False)
    window.clean_cb.setChecked(False)
    assert not window.run_button.isEnabled()

    # Export to Excel alone is a valid action
    window.export_cb.setChecked(True)
    assert window.run_button.isEnabled()
    window.export_cb.setChecked(False)
    assert not window.run_button.isEnabled()

    # Check Enrich -> email container visible; disabled until valid email
    window.enrich_cb.setChecked(True)
    assert not window.email_container.isHidden()
    assert not window.run_button.isEnabled()

    window.email_edit.setText("invalid-email")
    assert not window.run_button.isEnabled()

    window.email_edit.setText("user@domain.org")
    assert window.run_button.isEnabled()


def test_conversion_only_validation(qtbot, sample_nbib_path) -> None:
    window = MainWindow()
    qtbot.addWidget(window)

    window.merge_cb.setChecked(False)
    window.clean_cb.setChecked(False)
    window.enrich_cb.setChecked(False)

    window.model.add_paths([sample_nbib_path])
    assert window.run_button.isEnabled()
    assert "converted to RIS" in window.plan_summary_label.text()


def test_aggregate_overwrite_dialog(qtbot, monkeypatch, tmp_path) -> None:
    existing_file = tmp_path / "test.ris"
    existing_file.write_text("dummy", encoding="utf-8")

    monkeypatch.setattr(
        QMessageBox,
        "question",
        lambda *args, **kwargs: QMessageBox.StandardButton.Yes,
    )
    assert confirm_aggregate_overwrite(None, [existing_file]) is True

    monkeypatch.setattr(
        QMessageBox,
        "question",
        lambda *args, **kwargs: QMessageBox.StandardButton.No,
    )
    assert confirm_aggregate_overwrite(None, [existing_file]) is False


def test_log_toggle_without_animations(qtbot) -> None:
    window = MainWindow()
    qtbot.addWidget(window)

    previous = animations_enabled()
    set_animations_enabled(False)

    try:
        window.log_toggle.setChecked(True)
        assert not window.log_panel.isHidden()

        window.log_toggle.setChecked(False)
        assert window.log_panel.isHidden()
    finally:
        set_animations_enabled(previous)


def test_stop_button_initial_state(qtbot) -> None:
    """Stop button exists and is disabled when no workflow is running."""
    window = MainWindow()
    qtbot.addWidget(window)

    assert window.stop_button is not None
    assert not window.stop_button.isEnabled()
    assert window.stop_button.objectName() == "StopButton"


def test_enrich_fields_always_visible(qtbot) -> None:
    """Enrich metadata fields remain visible regardless of checkbox state."""
    window = MainWindow()
    qtbot.addWidget(window)

    # Unchecked: visible but disabled
    window.enrich_cb.setChecked(False)
    assert not window.email_container.isHidden()
    assert not window.email_edit.isEnabled()
    assert not window.delay_spin.isEnabled()

    # Checked: visible and enabled
    window.enrich_cb.setChecked(True)
    assert not window.email_container.isHidden()
    assert window.email_edit.isEnabled()
    assert window.delay_spin.isEnabled()


def test_workflow_lock_and_restore(qtbot, sample_ris_path) -> None:
    """Verify the full lock/unlock cycle without starting a real workflow."""
    window = MainWindow()
    qtbot.addWidget(window)
    window.model.add_paths([sample_ris_path])

    # Precondition: controls are interactive
    assert window.file_widget.isEnabled()
    assert window.merge_cb.isEnabled()
    assert window.run_button.isEnabled()
    assert not window.stop_button.isEnabled()
    assert window.log_toggle.isEnabled()

    # Simulate workflow start
    window._set_workflow_running(True)

    assert not window.file_widget.isEnabled()
    assert not window.merge_cb.isEnabled()
    assert not window.clean_cb.isEnabled()
    assert not window.enrich_cb.isEnabled()
    assert not window.export_cb.isEnabled()
    assert not window.email_edit.isEnabled()
    assert not window.delay_spin.isEnabled()
    assert not window.output_dir_edit.isEnabled()
    assert not window._browse_btn.isEnabled()
    assert not window.run_button.isEnabled()
    assert window.stop_button.isEnabled()
    assert window.log_toggle.isEnabled()

    # Simulate workflow end
    window._set_workflow_running(False)

    assert window.file_widget.isEnabled()
    assert window.merge_cb.isEnabled()
    assert window.clean_cb.isEnabled()
    assert window.enrich_cb.isEnabled()
    assert window.output_dir_edit.isEnabled()
    assert window._browse_btn.isEnabled()
    assert window.run_button.isEnabled()
    assert not window.stop_button.isEnabled()
    assert window.log_toggle.isEnabled()


def test_menu_bar_has_file_and_help(qtbot) -> None:
    window = MainWindow()
    qtbot.addWidget(window)

    titles = [action.text() for action in window.menuBar().actions()]
    assert titles == ["&File", "&Help"]


def test_output_dir_is_excluded_from_folder_scans(qtbot, tmp_path) -> None:
    window = MainWindow()
    qtbot.addWidget(window)
    window.output_dir_edit.setText(str(tmp_path / "out"))

    assert window._output_dirs_to_skip() == [tmp_path / "out"]
