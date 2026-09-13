"""Crash-safe file input and output helpers."""

from __future__ import annotations

import contextlib
import os
import tempfile
from pathlib import Path

__all__ = ["atomic_write_text", "read_text_utf8"]


def read_text_utf8(path: str | Path) -> str:
    """Read a text file as UTF-8, transparently stripping a BOM if present."""
    return Path(path).read_text(encoding="utf-8-sig")


def atomic_write_text(
    path: str | Path,
    text: str,
    encoding: str = "utf-8",
) -> None:
    """Write text crash-safely using a temporary file and atomic replacement."""
    target = Path(path).expanduser()
    target.parent.mkdir(parents=True, exist_ok=True)

    fd, tmp_path = tempfile.mkstemp(
        dir=str(target.parent),
        prefix=f".{target.name}.",
        suffix=".tmp",
        text=False,
    )

    try:
        handle = os.fdopen(fd, "w", encoding=encoding, newline="")
    except Exception:
        os.close(fd)
        raise

    try:
        with handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, target)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp_path)
        raise
