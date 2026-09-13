"""GUI application entry point for risforge."""

from __future__ import annotations

import logging
import os
import sys

from PySide6.QtWidgets import QApplication

from risforge.gui_icon import load_app_icon
from risforge.gui_main_window import MainWindow
from risforge.gui_theme import Theme, apply_theme


def main() -> int:
    """Launch the RisForge GUI application."""
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )

    app = QApplication.instance() or QApplication(sys.argv)
    app.setApplicationName("RisForge")
    app.setOrganizationName("Amyr")

    if os.name == "nt":
        # Ensures Windows taskbar groups this process under its own icon
        # instead of a generic pythonw.exe grouping.
        try:
            import ctypes

            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
                "Amyr.RisForge"
            )
        except Exception:  # noqa: BLE001, S110 - cosmetic, never block startup
            pass

    icon = load_app_icon()
    if not icon.isNull():
        app.setWindowIcon(icon)

    apply_theme(app, Theme.SYSTEM)

    window = MainWindow()
    window.show()

    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
