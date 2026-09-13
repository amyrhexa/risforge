"""Exception hierarchy for risforge."""

from __future__ import annotations


class RisForgeError(Exception):
    """Base class for risforge-specific exceptions."""


class RisParsingError(RisForgeError, ValueError):
    """Raised when a RIS file cannot be decoded or read as text."""


class ConversionError(RisForgeError, ValueError):
    """Raised when an NBIB or plain text citation conversion fails."""
