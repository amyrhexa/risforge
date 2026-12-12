from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QSettings

TESTS_DIR = Path(__file__).parent


class _MockResponse:
    def __init__(self, status_code: int, payload: dict[str, Any]) -> None:
        self.status_code = status_code
        self._payload = payload

    def json(self) -> dict[str, Any]:
        return self._payload


class MockSession:
    """Mock session intercepting all API requests."""

    def __init__(self, routes: dict[str, dict[str, Any]]) -> None:
        self.routes = routes
        self.headers: dict[str, str] = {}
        self.calls: list[str] = []

    def get(self, url: str, timeout: int = 10) -> _MockResponse:
        self.calls.append(url)
        for fragment, payload in self.routes.items():
            if fragment in url:
                return _MockResponse(200, payload)
        return _MockResponse(404, {})


@pytest.fixture(autouse=True)
def _isolated_qsettings(tmp_path, monkeypatch):
    """Point the window's QSettings at a throw-away file, never the real one."""
    from risforge import gui_main_window

    ini = str(tmp_path / "settings.ini")
    monkeypatch.setattr(
        gui_main_window,
        "QSettings",
        lambda *_a: QSettings(ini, QSettings.Format.IniFormat),
    )


@pytest.fixture
def sample_ris_path() -> Path:
    return TESTS_DIR / "sample.ris"


@pytest.fixture
def sample_nbib_path() -> Path:
    return TESTS_DIR / "sample.nbib"


@pytest.fixture
def sample_txt_path() -> Path:
    return TESTS_DIR / "sample.txt"


@pytest.fixture
def multi_source_paths(tmp_path: Path) -> list[Path]:
    """Generate three source files sharing a duplicate entry for merge/dedup tests."""
    scopus = tmp_path / "scopus.ris"
    pubmed = tmp_path / "pubmed.ris"
    wos = tmp_path / "wos.ris"

    shared_doi = "10.1016/j.neuroimage.2022.99999"

    scopus.write_text(
        f"""TY  - JOUR
AU  - Smith, John A.
TI  - Deep Learning for Diffusion MRI Tractography
DO  - {shared_doi}
ER  -

TY  - JOUR
AU  - Unique, Scopus
TI  - Cortical thickness changes in early Parkinson's disease
ER  -

TY  - JOUR
AU  - Broken, Block
TI  - Missing end marker
""",
        encoding="utf-8",
    )

    pubmed.write_text(
        f"""TY  - JOUR
AU  - Doe, Jane
TI  - Machine learning applications in neuroimaging: a review
ER  -

TY  - JOUR
AU  - Smith, J.A.
TI  - Deep Learning for Diffusion MRI Tractography
DO  - {shared_doi}
AB  - Second copy of the same paper with abstract.
ER  -
""",
        encoding="utf-8",
    )

    wos.write_text(
        f"""TY  - JOUR
AU  - Lee, Sam
TI  - Structural connectome differences in schizophrenia
ER  -

TY  - JOUR
AU  - Smith, JA
TI  - Deep Learning for Diffusion MRI Tractography
DO  - {shared_doi}
KW  - diffusion MRI
KW  - tractography
ER  -
""",
        encoding="utf-8",
    )

    return [scopus, pubmed, wos]
