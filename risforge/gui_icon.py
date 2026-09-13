"""Application icon loading from packaged resources."""

from __future__ import annotations

import logging
from pathlib import Path

from PySide6.QtGui import QIcon

logger = logging.getLogger(__name__)

_RESOURCES_DIR = Path(__file__).parent / "resources" / "icons"
_ICON_SIZES = (16, 24, 32, 48, 64, 128, 256)


def load_app_icon() -> QIcon:
    """Load the multi-resolution application icon, falling back gracefully."""
    icon = QIcon()

    if not _RESOURCES_DIR.is_dir():
        logger.warning("Icon resource directory missing: %s", _RESOURCES_DIR)
        return icon

    for size in _ICON_SIZES:
        png = _RESOURCES_DIR / f"risforge-{size}.png"
        if png.exists():
            icon.addFile(str(png))

    if icon.isNull():
        fallback = _RESOURCES_DIR / "icon.svg"
        if fallback.exists():
            icon.addFile(str(fallback))

    return icon
