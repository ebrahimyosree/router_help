"""Native GUI smoke tests (offscreen Qt).

These construct the real MainWindow against a real bridge and drive the
embedded QWebEngineView to the proxied device page. They are skipped when the
Qt platform cannot be initialized in the current environment.
"""

from __future__ import annotations

import os

import pytest

pytest.importorskip("PySide6")


@pytest.fixture(scope="module")
def qapp(tmp_path_factory):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    os.environ.setdefault("QTWEBENGINE_DISABLE_SANDBOX", "1")
    os.environ.setdefault(
        "QTWEBENGINE_CHROMIUM_FLAGS", "--disable-gpu --no-sandbox"
    )
    root = tmp_path_factory.mktemp("gui")
    os.environ["XDG_CONFIG_HOME"] = str(root / "config")
    os.environ["XDG_DATA_HOME"] = str(root / "data")
    from app.application import create_application

    app = create_application([])
    yield app


def _build_window(qapp):
    from app.launch_options import LaunchOptions
    from app.main_window import MainWindow
    from bridge.lifecycle import BridgeRuntime, RuntimeOptions
    from tests.conftest import free_port

    runtime_options = RuntimeOptions(
        port=free_port(),
        target="192.168.1.1",
        preset="auto",
        register_gui_opener=True,
    )
    runtime = BridgeRuntime(runtime_options)
    assert runtime.start()
    window = MainWindow(runtime, runtime_options, LaunchOptions())
    return window


def test_main_window_contains_required_controls(qapp):
    from PySide6.QtCore import Qt

    window = _build_window(qapp)
    try:
        assert window.windowTitle() == "router_help"
        assert window._title_label.text() == "router_help"
        assert window._address_edit.text() == "192.168.1.1"
        assert window._preset_combo.count() == 7
        assert window._browser is not None
        assert window._status_chip.property("running") == "true"
        assert window._connect_button.isEnabled()
        assert window._disconnect_button.isEnabled()
        assert window._reset_button is not None
        assert window._log_view is not None
        assert window._banner is not None

        # The browser owns the window: the log starts collapsed.
        assert window._log_panel.isHidden()
        assert not window._toggle_log_button.isChecked()

        # Collapsible log panel round-trip keeps the splitter adjustable.
        window._toggle_log_button.setChecked(True)
        qapp.processEvents()
        assert not window._log_panel.isHidden()
        assert window._toggle_log_action.isChecked()
        assert len(window._splitter.sizes()) == 2
        window._toggle_log_button.setChecked(False)
        qapp.processEvents()
        assert window._log_panel.isHidden()

        # Focus mode hides the chrome and comes back cleanly (Esc path).
        window._enter_focus_mode()
        assert window._focus_mode
        assert window._header.isHidden()
        assert window._device_panel.isHidden()
        window._escape_focus_mode()
        assert not window._focus_mode
        assert not window._header.isHidden()

        window._apply_language("ar")
        assert window.layoutDirection() == Qt.LayoutDirection.RightToLeft
        assert window._address_label.text() == "عنوان الجهاز"
        assert window._connect_button.text() == "اتصال"

        window._apply_language("en")
        assert window.layoutDirection() == Qt.LayoutDirection.LeftToRight
        assert window._connect_button.text() == "Connect"

        # Device switching through the same validation seam as the control API.
        window._address_edit.setText("http://127.0.0.1:1")
        window._connect()
        assert window._runtime.server.snapshot().target == "http://127.0.0.1:1"

        # Fix stuck login clears the profile state and reports success.
        window._reset_session()
        assert window._banner.text() == window._tr("session_reset")
        assert window._runtime.server.snapshot().cached_assets == 0

        # Invalid addresses surface in the error banner and do not switch.
        window._address_edit.setText("bad host")
        window._connect()
        assert window._banner.isVisible() or window._banner.text()
        assert window._runtime.server.snapshot().target == "http://127.0.0.1:1"
    finally:
        window.shutdown()


def test_browser_occupies_most_of_the_window(qapp):
    window = _build_window(qapp)
    try:
        window.show()
        qapp.processEvents()
        central_height = window.centralWidget().height()
        browser_height = window._browser.height()
        assert central_height > 0
        ratio = browser_height / central_height
        # The brief asks for ~75-85% of the window with the log collapsed.
        assert ratio >= 0.75, f"browser only occupies {ratio:.0%} of the window"

        # Showing the log shrinks the browser but keeps it dominant/adjustable.
        window._toggle_log_button.setChecked(True)
        qapp.processEvents()
        sizes = window._splitter.sizes()
        assert sizes[0] > sizes[1]
        assert sizes[1] >= 80
        window._splitter.setSizes([sizes[0] + sizes[1] - 100, 100])
        qapp.processEvents()
        assert window._splitter.sizes()[1] <= sizes[1]
    finally:
        window.shutdown()


def test_gui_disconnect_and_reconnect(qapp):
    window = _build_window(qapp)
    try:
        first_runtime = window._runtime
        window._disconnect()
        assert window._runtime is None
        assert not window._disconnect_button.isEnabled()

        window._address_edit.setText("http://127.0.0.1:1")
        window._connect()
        assert window._runtime is not None
        assert window._runtime is not first_runtime
        assert window._runtime.is_running()
        assert window._runtime.server.snapshot().target == "http://127.0.0.1:1"
    finally:
        window.shutdown()


def test_embedded_browser_loads_device_page(qapp):
    from PySide6.QtCore import QEventLoop, QTimer

    window = _build_window(qapp)
    try:
        loop = QEventLoop()
        result = {}

        def finished(ok: bool):
            result["ok"] = ok
            loop.quit()

        window._browser.load_finished.connect(finished)
        window.open_device_page()
        timeout = QTimer()
        timeout.setSingleShot(True)
        timeout.timeout.connect(loop.quit)
        timeout.start(20000)
        loop.exec()

        assert result.get("ok") is True
        url = window._browser.current_url()
        assert url.port() == window._runtime.process.proxy_port()
        # The unreachable target still renders the bridge's 502 error page,
        # which proves the embedded view is talking to the local device plane.
        assert url.host() in ("localhost", "127.0.0.1")
    finally:
        window.shutdown()
