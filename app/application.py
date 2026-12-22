"""Qt application orchestration.

Launch sequence:

1. initialize Qt,
2. start the local bridge (both planes) or reuse a running instance,
3. build and show the native window,
4. point the embedded browser at the proxied device interface,
5. manage graceful shutdown.
"""

from __future__ import annotations

import signal
import sys

from PySide6.QtCore import QTimer
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication

from app.launch_options import LaunchOptions
from app.launcher import show_info
from app.main_window import ICON_PATH, MainWindow
from app.settings import startup_language
from app.theme import apply_theme
from app.translations import gui_text
from bridge.lifecycle import BridgeRuntime, RuntimeOptions


def create_application(argv: list[str] | None = None) -> QApplication:
    existing = QApplication.instance()
    if existing is not None:
        return existing  # type: ignore[return-value]
    app = QApplication(argv if argv is not None else sys.argv)
    app.setApplicationName("router_help")
    app.setOrganizationName("router_help")
    app.setApplicationDisplayName("router_help")
    app.setApplicationVersion("dev")
    app.setWindowIcon(QIcon(str(ICON_PATH)))
    apply_theme(app)
    return app


def _install_sigint_handler(app: QApplication) -> None:
    """Let Ctrl+C reach the Qt loop: signals run when the timer yields to Python."""
    signal.signal(signal.SIGINT, lambda *_: app.quit())
    timer = QTimer(app)
    timer.setInterval(200)
    timer.timeout.connect(lambda: None)
    timer.start()


def run_application(options: LaunchOptions, argv: list[str] | None = None) -> int:
    app = create_application(argv)
    language = startup_language()

    runtime_options = RuntimeOptions(
        port=options.port,
        target=options.target,
        preset=options.preset,
        startup_timeout=0.0,  # the native window is the opener and connects at once
        on_stdout_log=print,
        register_gui_opener=True,
    )
    runtime = BridgeRuntime(runtime_options)
    try:
        started = runtime.start()
    except Exception as error:  # noqa: BLE001 - surfaced to the user
        from PySide6.QtWidgets import QMessageBox

        QMessageBox.critical(None, "router_help", str(error))
        return 1

    if not started:
        show_info(
            gui_text(language, "already_running_text").format(
                url=runtime.process.opener_url()
            ),
            gui_text(language, "already_running"),
        )
        return 0

    window = MainWindow(runtime, runtime_options, options)
    window.show()
    if not options.no_browser:
        window.open_device_page()

    app.aboutToQuit.connect(window.shutdown)
    _install_sigint_handler(app)
    return app.exec()
