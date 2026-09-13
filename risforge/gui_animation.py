"""Subtle UI animations with instantaneous fallback when disabled."""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QAbstractAnimation, QEasingCurve, QPropertyAnimation
from PySide6.QtWidgets import QGraphicsOpacityEffect, QWidget

ANIMATION_DURATION_MS = 160

_ANIMATIONS_ENABLED = True


def animations_enabled() -> bool:
    """Return whether UI animations are globally enabled."""
    return _ANIMATIONS_ENABLED


def set_animations_enabled(enabled: bool) -> None:
    """Globally enable or disable UI animations."""
    global _ANIMATIONS_ENABLED
    _ANIMATIONS_ENABLED = enabled


def animate_height(
    widget: QWidget,
    start: int,
    end: int,
    duration_ms: int = ANIMATION_DURATION_MS,
    on_finished: Callable[[], None] | None = None,
) -> QPropertyAnimation | None:
    """Animate a widget's maximumHeight between start and end values."""
    if not _ANIMATIONS_ENABLED:
        widget.setMaximumHeight(end)
        if on_finished is not None:
            on_finished()
        return None

    animation = QPropertyAnimation(widget, b"maximumHeight", widget)
    animation.setDuration(duration_ms)
    animation.setStartValue(start)
    animation.setEndValue(end)
    animation.setEasingCurve(QEasingCurve.Type.InOutQuad)

    if on_finished is not None:
        animation.finished.connect(on_finished)

    animation.start(QAbstractAnimation.DeletionPolicy.DeleteWhenStopped)
    return animation


def fade_in(
    widget: QWidget,
    duration_ms: int = ANIMATION_DURATION_MS,
) -> QPropertyAnimation | None:
    """Fade a widget in using a temporary opacity effect."""
    if not _ANIMATIONS_ENABLED:
        widget.setGraphicsEffect(None)
        return None

    effect = QGraphicsOpacityEffect(widget)
    widget.setGraphicsEffect(effect)

    animation = QPropertyAnimation(effect, b"opacity", widget)
    animation.setDuration(duration_ms)
    animation.setStartValue(0.0)
    animation.setEndValue(1.0)
    animation.setEasingCurve(QEasingCurve.Type.OutCubic)
    animation.finished.connect(lambda: widget.setGraphicsEffect(None))
    animation.start(QAbstractAnimation.DeletionPolicy.DeleteWhenStopped)
    return animation
