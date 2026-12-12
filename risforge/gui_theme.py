"""Centralized desktop styling and theme management."""

from __future__ import annotations

from enum import Enum

from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QApplication


class Theme(str, Enum):
    LIGHT = "light"
    DARK = "dark"
    SYSTEM = "system"


LIGHT_PALETTE: dict[str, str] = {
    "bg": "#f6f8fa",
    "surface": "#ffffff",
    "surface_alt": "#f0f2f5",
    "surface_raised": "#ffffff",
    "border": "#d0d7de",
    "border_light": "#e4e8ec",
    "text": "#1f2328",
    "text_muted": "#59636e",
    "text_subtle": "#8c959f",
    "accent": "#0969da",
    "accent_hover": "#0550ae",
    "accent_pressed": "#04376e",
    "accent_subtle": "#ddf4ff",
    "accent_text": "#ffffff",
    "focus": "#0969da",
    "hover": "#f3f4f6",
    "danger": "#cf222e",
    "success": "#1a7f37",
    "warning": "#9a6700",
    "disabled_text": "#8c959f",
    "disabled_bg": "#eff2f5",
    "disabled_border": "#d8dee4",
    "scrollbar": "#cdd3da",
    "scrollbar_hover": "#afb8c1",
    "tooltip_bg": "#24292f",
    "tooltip_text": "#ffffff",
    "tooltip_border": "#24292f",
}

DARK_PALETTE: dict[str, str] = {
    "bg": "#0d1117",
    "surface": "#161b22",
    "surface_alt": "#21262d",
    "surface_raised": "#2d333b",
    "border": "#30363d",
    "border_light": "#21262d",
    "text": "#e6edf3",
    "text_muted": "#8b949e",
    "text_subtle": "#6e7681",
    "accent": "#2f81f7",
    "accent_hover": "#4493f8",
    "accent_pressed": "#1f6feb",
    "accent_subtle": "#12263f",
    "accent_text": "#ffffff",
    "focus": "#2f81f7",
    "hover": "#1c2129",
    "danger": "#f85149",
    "success": "#3fb950",
    "warning": "#d29922",
    "disabled_text": "#484f58",
    "disabled_bg": "#21262d",
    "disabled_border": "#30363d",
    "scrollbar": "#3d444d",
    "scrollbar_hover": "#484f58",
    "tooltip_bg": "#2d333b",
    "tooltip_text": "#e6edf3",
    "tooltip_border": "#444c56",
}

_ACTIVE_PALETTE: dict[str, str] = LIGHT_PALETTE


def _build_stylesheet(palette: dict[str, str]) -> str:
    return f"""
QWidget {{
    background-color: {palette["bg"]};
    color: {palette["text"]};
    font-size: 13px;
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
}}

QMainWindow {{
    background-color: {palette["bg"]};
}}

QGroupBox {{
    background-color: {palette["surface"]};
    border: 1px solid {palette["border"]};
    border-radius: 6px;
    margin-top: 14px;
    padding: 12px;
    font-weight: 600;
}}

QGroupBox::title {{
    subcontrol-origin: margin;
    left: 10px;
    padding: 0 4px;
    color: {palette["text"]};
}}

QLabel#HeaderTitle {{
    font-size: 20px;
    font-weight: 700;
    color: {palette["text"]};
}}

QLabel#HeaderSubtitle {{
    font-size: 13px;
    color: {palette["text_muted"]};
    margin-bottom: 8px;
}}

QLabel#HelperText,
QLabel#MutedLabel {{
    color: {palette["text_muted"]};
    font-size: 12px;
}}

QLabel#ValidationWarning {{
    color: {palette["danger"]};
    font-weight: 600;
    font-size: 12px;
}}

QLabel#PlanSummary {{
    background-color: {palette["surface_alt"]};
    border: 1px solid {palette["border"]};
    border-radius: 5px;
    padding: 8px 12px;
    font-weight: 600;
    color: {palette["accent"]};
}}

QPushButton {{
    background-color: {palette["surface"]};
    border: 1px solid {palette["border"]};
    color: {palette["text"]};
    border-radius: 5px;
    padding: 6px 14px;
    font-weight: 500;
}}

QPushButton:hover {{
    background-color: {palette["surface_alt"]};
    border-color: {palette["accent"]};
}}

QPushButton:pressed {{
    background-color: {palette["border_light"]};
}}

QPushButton:focus {{
    border-color: {palette["focus"]};
}}

QPushButton:disabled {{
    color: {palette["disabled_text"]};
    background-color: {palette["disabled_bg"]};
    border-color: {palette["disabled_border"]};
}}

QPushButton#PrimaryButton {{
    background-color: {palette["accent"]};
    color: {palette["accent_text"]};
    border: none;
    font-weight: 600;
    padding: 8px 20px;
    border-radius: 5px;
}}

QPushButton#PrimaryButton:hover {{
    background-color: {palette["accent_hover"]};
}}

QPushButton#PrimaryButton:pressed {{
    background-color: {palette["accent_pressed"]};
}}

QPushButton#PrimaryButton:focus {{
    background-color: {palette["accent_hover"]};
}}

QPushButton#PrimaryButton:disabled {{
    background-color: {palette["disabled_border"]};
    color: {palette["disabled_text"]};
}}

QPushButton#StopButton {{
    background-color: {palette["danger"]};
    color: {palette["accent_text"]};
    border: none;
    font-weight: 600;
    padding: 8px 20px;
    border-radius: 5px;
}}

QPushButton#StopButton:hover {{
    background-color: {palette["accent_pressed"]};
}}

QPushButton#StopButton:disabled {{
    background-color: {palette["disabled_bg"]};
    color: {palette["disabled_text"]};
    border: 1px solid {palette["disabled_border"]};
}}

QCheckBox {{
    font-weight: 600;
    spacing: 8px;
}}

QCheckBox:disabled {{
    color: {palette["disabled_text"]};
}}

QCheckBox::indicator {{
    width: 16px;
    height: 16px;
    border: 1px solid {palette["border"]};
    border-radius: 4px;
    background-color: {palette["surface"]};
}}

QCheckBox::indicator:hover {{
    border-color: {palette["accent"]};
}}

QCheckBox::indicator:checked {{
    background-color: {palette["accent"]};
    border-color: {palette["accent"]};
}}

QCheckBox::indicator:checked:hover {{
    background-color: {palette["accent_hover"]};
    border-color: {palette["accent_hover"]};
}}

QCheckBox::indicator:checked:disabled {{
    background-color: {palette["disabled_border"]};
    border-color: {palette["disabled_border"]};
}}

QLineEdit,
QSpinBox,
QDoubleSpinBox,
QComboBox {{
    background-color: {palette["surface"]};
    color: {palette["text"]};
    border: 1px solid {palette["border"]};
    border-radius: 5px;
    padding: 5px 8px;
    selection-background-color: {palette["accent"]};
}}

QLineEdit:focus,
QSpinBox:focus,
QDoubleSpinBox:focus,
QComboBox:focus {{
    border: 1px solid {palette["focus"]};
}}

QLineEdit:disabled,
QSpinBox:disabled,
QDoubleSpinBox:disabled,
QComboBox:disabled {{
    background-color: {palette["disabled_bg"]};
    color: {palette["disabled_text"]};
    border-color: {palette["disabled_border"]};
}}

QLineEdit::placeholder {{
    color: {palette["text_subtle"]};
}}

QTableView {{
    background-color: {palette["surface"]};
    color: {palette["text"]};
    alternate-background-color: {palette["surface_alt"]};
    gridline-color: {palette["border_light"]};
    border: 1px solid {palette["border"]};
    border-radius: 5px;
    selection-background-color: {palette["accent"]};
    selection-color: {palette["accent_text"]};
}}

QTableView::item:hover {{
    background-color: {palette["hover"]};
}}

QTableView::item:selected {{
    background-color: {palette["accent"]};
    color: {palette["accent_text"]};
}}

QHeaderView::section {{
    background-color: {palette["surface_alt"]};
    color: {palette["text"]};
    border: none;
    border-bottom: 1px solid {palette["border"]};
    padding: 6px 8px;
    font-weight: 600;
}}

QProgressBar {{
    background-color: {palette["surface_alt"]};
    border: 1px solid {palette["border"]};
    border-radius: 5px;
    text-align: center;
    height: 18px;
    font-weight: 600;
    font-size: 11px;
    color: {palette["text"]};
}}

QProgressBar::chunk {{
    background-color: {palette["accent"]};
    border-radius: 4px;
}}

QPlainTextEdit#LogPanel {{
    background-color: {palette["surface"]};
    color: {palette["text"]};
    border: 1px solid {palette["border"]};
    border-radius: 5px;
    font-family: "SFMono-Regular", Menlo, Consolas, Monaco, monospace;
    font-size: 11px;
    padding: 6px;
}}

QToolButton {{
    border: none;
    background-color: transparent;
    color: {palette["text_muted"]};
    font-weight: 600;
    padding: 4px;
}}

QToolButton:hover {{
    color: {palette["text"]};
}}

QToolButton:checked,
QToolButton:pressed {{
    color: {palette["accent"]};
}}

QScrollArea {{
    border: none;
    background-color: transparent;
}}

QScrollBar:vertical {{
    background: transparent;
    width: 10px;
    margin: 0;
    border: none;
}}

QScrollBar::handle:vertical {{
    background: {palette["scrollbar"]};
    min-height: 24px;
    border-radius: 5px;
}}

QScrollBar::handle:vertical:hover {{
    background: {palette["scrollbar_hover"]};
}}

QScrollBar::add-line:vertical,
QScrollBar::sub-line:vertical {{
    height: 0;
}}

QScrollBar::add-page:vertical,
QScrollBar::sub-page:vertical {{
    background: transparent;
}}

QScrollBar:horizontal {{
    background: transparent;
    height: 10px;
    margin: 0;
    border: none;
}}

QScrollBar::handle:horizontal {{
    background: {palette["scrollbar"]};
    min-width: 24px;
    border-radius: 5px;
}}

QScrollBar::handle:horizontal:hover {{
    background: {palette["scrollbar_hover"]};
}}

QScrollBar::add-line:horizontal,
QScrollBar::sub-line:horizontal {{
    width: 0;
}}

QScrollBar::add-page:horizontal,
QScrollBar::sub-page:horizontal {{
    background: transparent;
}}

QToolTip {{
    background-color: {palette["tooltip_bg"]};
    color: {palette["tooltip_text"]};
    border: 1px solid {palette["tooltip_border"]};
    border-radius: 4px;
    padding: 4px 8px;
}}

QMenuBar {{
    background-color: {palette["surface"]};
    border-bottom: 1px solid {palette["border"]};
}}

QMenuBar::item {{
    padding: 5px 10px;
    background: transparent;
}}

QMenuBar::item:selected {{
    background-color: {palette["hover"]};
    border-radius: 4px;
}}

QMenu {{
    background-color: {palette["surface_raised"]};
    color: {palette["text"]};
    border: 1px solid {palette["border"]};
    border-radius: 6px;
    padding: 4px;
}}

QMenu::item {{
    padding: 6px 18px;
    border-radius: 4px;
    background: transparent;
}}

QMenu::item:selected {{
    background-color: {palette["accent"]};
    color: {palette["accent_text"]};
}}

QMenu::separator {{
    height: 1px;
    background: {palette["border"]};
    margin: 4px 8px;
}}
"""


def active_palette() -> dict[str, str]:
    """Return the currently applied color palette."""
    return _ACTIVE_PALETTE


def resolve_system_theme() -> Theme:
    """Detect OS light or dark appearance."""
    try:
        scheme = QGuiApplication.styleHints().colorScheme()
        if scheme == Qt.ColorScheme.Dark:
            return Theme.DARK
    except Exception:  # noqa: BLE001, S110
        pass
    return Theme.LIGHT


def apply_theme(app: QApplication, theme: Theme = Theme.SYSTEM) -> None:
    """Apply chosen theme to the Qt application."""
    global _ACTIVE_PALETTE

    resolved = resolve_system_theme() if theme is Theme.SYSTEM else theme
    palette = DARK_PALETTE if resolved is Theme.DARK else LIGHT_PALETTE

    _ACTIVE_PALETTE = palette
    app.setStyleSheet(_build_stylesheet(palette))
