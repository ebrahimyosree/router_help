"""Desktop shell integration.

Desktop shell integration: opens external URLs, reports errors through Qt
dialogs and keeps console output available for terminal launches.
"""

from __future__ import annotations

import sys

from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QMessageBox


def open_external_url(url: str) -> bool:
    return QDesktopServices.openUrl(QUrl(url))


def report_launch_error(message: str, title: str = "router_help", parent=None) -> None:
    print(message, file=sys.stderr)
    if parent is not None:
        QMessageBox.critical(parent, title, message)


def show_info(message: str, title: str, parent=None) -> None:
    QMessageBox.information(parent, title, message)
