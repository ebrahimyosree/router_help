"""Embedded router browser.

The router interface is shown inside the application with a Qt WebEngine
view, so no external browser is needed, while the local bridge remains the
only browsing target.

The browser is the centerpiece of the window: the toolbar is deliberately
compact (28 px icon buttons, one address line) so the web content gets almost
all of the available space.
"""

from __future__ import annotations

import html

from PySide6.QtCore import QStandardPaths, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QIcon
from PySide6.QtWebEngineCore import (
    QWebEnginePage,
    QWebEngineProfile,
    QWebEngineSettings,
)
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLineEdit,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from app.translations import RESOURCES_DIR

_ICON_DIR = RESOURCES_DIR / "icons"
_LOOPBACK_HOSTS = {"localhost", "127.0.0.1", "::1", "[::1]"}


def _icon(name: str) -> QIcon:
    return QIcon(str(_ICON_DIR / name))


def _is_loopback_url(url: QUrl) -> bool:
    return url.host().lower() in _LOOPBACK_HOSTS


class _RouterPage(QWebEnginePage):
    def __init__(self, profile: QWebEngineProfile, parent) -> None:
        super().__init__(profile, parent)
        self.external_url_opened = None

    def acceptNavigationRequest(self, url: QUrl, nav_type, is_main_frame: bool) -> bool:
        if not is_main_frame:
            return True
        if url.scheme() in ("http", "https") and not _is_loopback_url(url):
            if self.external_url_opened is not None:
                self.external_url_opened(url)
            QDesktopServices.openUrl(url)
            return False
        return super().acceptNavigationRequest(url, nav_type, is_main_frame)

    def certificateError(self, error) -> bool:  # noqa: N802 - Qt override
        # The bridge is plain HTTP on loopback; never trust a bad certificate.
        return False

    def createWindow(self, window_type):  # noqa: N802 - Qt override
        # Open popups in the same view instead of spawning untracked windows.
        return self


_SHARED_PROFILE: QWebEngineProfile | None = None


def _shared_profile() -> QWebEngineProfile:
    """One persistent profile per process: cookies survive widget recreation."""
    global _SHARED_PROFILE
    if _SHARED_PROFILE is None:
        from PySide6.QtWidgets import QApplication

        application = QApplication.instance()
        profile = QWebEngineProfile("router_help", application)
        storage = QStandardPaths.writableLocation(
            QStandardPaths.StandardLocation.AppDataLocation
        )
        profile.setPersistentStoragePath(storage)
        profile.setCachePath(storage + "/cache")
        profile.setHttpCacheType(QWebEngineProfile.HttpCacheType.DiskHttpCache)
        profile.setPersistentCookiesPolicy(
            QWebEngineProfile.PersistentCookiesPolicy.ForcePersistentCookies
        )
        _SHARED_PROFILE = profile
    return _SHARED_PROFILE


class BrowserWidget(QWidget):
    url_changed = Signal(str)
    load_finished = Signal(bool)
    title_changed = Signal(str)
    load_error = Signal(str)
    fullscreen_toggle_requested = Signal()
    page_fullscreen_requested = Signal(bool)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("BrowserPanel")

        self._profile = _shared_profile()
        self._page = _RouterPage(self._profile, self)
        self._page.external_url_opened = self._external_opened
        if hasattr(self._page, "fullScreenRequested"):
            self._page.fullScreenRequested.connect(self._on_page_fullscreen)

        self._view = QWebEngineView(self)
        self._view.setPage(self._page)
        settings = self._view.settings()
        settings.setAttribute(
            QWebEngineSettings.WebAttribute.JavascriptEnabled, True
        )
        settings.setAttribute(
            QWebEngineSettings.WebAttribute.LocalStorageEnabled, True
        )
        settings.setAttribute(QWebEngineSettings.WebAttribute.PluginsEnabled, False)

        self._back_button = self._make_nav_button(
            "back.svg", "Back", self.go_back
        )
        self._forward_button = self._make_nav_button(
            "forward.svg", "Forward", self.go_forward
        )
        self._reload_button = self._make_nav_button(
            "reload.svg", "Reload", self.reload
        )
        self._home_button = self._make_nav_button(
            "home.svg", "Device home", self.home
        )
        self._fullscreen_button = self._make_nav_button(
            "fullscreen.svg", "Fullscreen", self.fullscreen_toggle_requested.emit
        )

        self._address = QLineEdit(self)
        self._address.setObjectName("AddressDisplay")
        self._address.setReadOnly(True)
        self._address.setPlaceholderText("about:blank")
        self._address.setMinimumHeight(26)

        nav = QHBoxLayout()
        nav.setContentsMargins(0, 0, 0, 0)
        nav.setSpacing(3)
        for button in (
            self._back_button,
            self._forward_button,
            self._reload_button,
            self._home_button,
        ):
            nav.addWidget(button)
        nav.addWidget(self._address, 1)
        nav.addWidget(self._fullscreen_button)

        self._progress = QProgressBar(self)
        self._progress.setObjectName("LoadProgress")
        self._progress.setRange(0, 100)
        self._progress.setTextVisible(False)
        self._progress.hide()

        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 6, 8, 8)
        layout.setSpacing(3)
        layout.addLayout(nav)
        layout.addWidget(self._progress)
        layout.addWidget(self._view, 1)

        self._home_url: QUrl | None = None
        self._fullscreen_active = False
        self._view.urlChanged.connect(self._on_url_changed)
        self._view.loadFinished.connect(self._on_load_finished)
        self._view.loadProgress.connect(self._on_progress)
        self._view.titleChanged.connect(self.title_changed)
        self._update_buttons()

    # ------------------------------------------------------------------ setup
    def _make_nav_button(self, icon_name: str, tooltip: str, slot) -> QPushButton:
        button = QPushButton(self)
        button.setObjectName("NavButton")
        button.setIcon(_icon(icon_name))
        button.setToolTip(tooltip)
        button.clicked.connect(slot)
        return button

    def set_texts(
        self,
        back: str,
        forward: str,
        reload: str,
        home: str,
        hint: str,
        fullscreen: str | None = None,
    ) -> None:
        self._back_button.setToolTip(back)
        self._forward_button.setToolTip(forward)
        self._reload_button.setToolTip(reload)
        self._home_button.setToolTip(home)
        # The address bar is a read-only display; the hint belongs on the
        # message page, not as an invitation to type into it.
        self._address.setPlaceholderText("about:blank")
        self._address.setToolTip(hint)
        if fullscreen:
            self._fullscreen_button.setToolTip(fullscreen)

    def set_fullscreen_state(self, active: bool) -> None:
        self._fullscreen_active = active
        self._fullscreen_button.setIcon(
            _icon("exit-fullscreen.svg" if active else "fullscreen.svg")
        )

    # -------------------------------------------------------------- navigation
    def set_home_url(self, url: QUrl) -> None:
        self._home_url = url

    def home_url(self) -> QUrl | None:
        return self._home_url

    def load_url(self, url: QUrl) -> None:
        self._view.setUrl(url)

    def load_device_root(self, proxy_port: int) -> None:
        self._home_url = QUrl(f"http://localhost:{proxy_port}/")
        self.load_url(self._home_url)

    def go_back(self) -> None:
        self._view.back()

    def go_forward(self) -> None:
        self._view.forward()

    def reload(self) -> None:
        self._view.reload()

    def home(self) -> None:
        if self._home_url is not None:
            self.load_url(self._home_url)

    def current_url(self) -> QUrl:
        return self._view.url()

    def view(self) -> QWebEngineView:
        return self._view

    # --------------------------------------------------------------- lifecycle
    def _on_url_changed(self, url: QUrl) -> None:
        self._address.setText(url.toString())
        self._address.setCursorPosition(0)
        self.url_changed.emit(url.toString())
        self._update_buttons()

    def _on_progress(self, value: int) -> None:
        self._progress.setValue(value)
        self._progress.setVisible(0 < value < 100)

    def _on_load_finished(self, ok: bool) -> None:
        self._progress.hide()
        self._update_buttons()
        if not ok:
            self.load_error.emit("Could not load the device page.")
        self.load_finished.emit(ok)

    def _on_page_fullscreen(self, request) -> None:
        request.accept()
        self.page_fullscreen_requested.emit(bool(request.toggleOn()))
        self.set_fullscreen_state(bool(request.toggleOn()))

    def _update_buttons(self) -> None:
        history = self._view.history()
        self._back_button.setEnabled(history.canGoBack())
        self._forward_button.setEnabled(history.canGoForward())

    def _external_opened(self, url: QUrl) -> None:
        self.load_error.emit(f"Opened externally: {url.toString()}")

    def show_message_page(self, title: str, message: str) -> None:
        self._view.setHtml(
            "<!DOCTYPE html><html><head><meta charset='utf-8'>"
            "<style>body{font-family:sans-serif;background:#15171D;color:#F3F4F6;"
            "display:flex;align-items:center;justify-content:center;height:90vh}"
            "main{max-width:520px;padding:24px;border:1px solid #343A46;"
            "border-radius:12px;background:#1E222B}h1{font-size:18px}"
            "p{color:#9CA3AF;line-height:1.5}</style></head><body><main>"
            f"<h1>{html.escape(title)}</h1><p>{html.escape(message)}</p>"
            "</main></body></html>"
        )

    def clear_session_data(self) -> None:
        self._profile.cookieStore().deleteAllCookies()
        self._profile.clearHttpCache()

    def shutdown(self) -> None:
        try:
            self._view.stop()
        except RuntimeError:
            return
        self._page.deleteLater()
        self._view.deleteLater()
