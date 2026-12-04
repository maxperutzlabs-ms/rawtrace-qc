from __future__ import annotations

import sys
from collections.abc import Iterator
from pathlib import Path

import pytest


@pytest.fixture(autouse=True)
def _isolate_data_directory(isolated_data_directory: Path) -> None:
    pass


@pytest.fixture(autouse=True)
def _delete_qt_widgets() -> Iterator[None]:
    """Delete the top-level Qt widgets that a test leaves behind.

    Closing a window only hides it. Without this, widgets pile up over the session and every later GUI test gets
    slower. PySide6 is only used here when a test has already imported it.
    """
    yield
    qt_widgets = sys.modules.get("PySide6.QtWidgets")
    application = qt_widgets.QApplication.instance() if qt_widgets is not None else None
    if application is None:
        return
    for widget in application.topLevelWidgets():
        widget.deleteLater()
    qt_core = sys.modules["PySide6.QtCore"]
    application.sendPostedEvents(None, qt_core.QEvent.Type.DeferredDelete)
