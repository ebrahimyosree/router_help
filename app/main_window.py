"""router_help native desktop window.

The native window carries the opener functions: device address, hardware
preset, connect/reset, live state, logs, diagnostics and quit. Supports English
LTR and Arabic RTL.

Layout priorities: the embedded router browser is the centerpiece (it gets all
remaining vertical space and the log panel starts collapsed); the connection
controls are a compact two-line toolbar.
"""

from __future__ import annotations

import html
from typing import ClassVar

from PySide6.QtCore import Qt, QThread, QTimer, Signal
from PySide6.QtGui import QAction, QIcon, QKeySequence, QPixmap, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QSplitter,
    QTextEdit,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from app.browser_widget import BrowserWidget
from app.launch_options import LaunchOptions
from app.settings import app_settings
from app.translations import RESOURCES_DIR, gui_text
from app.theme import apply_theme
from bridge.lifecycle import BridgeRuntime, RuntimeOptions
from devices.gateway import detect_default_gateway
from devices.models import TargetValidationError
from devices.profiles import BUILTIN_PRESETS
from transport.client import SelfTargetBlockedError
from transport.legacy_tls import backend_capabilities

ICON_PATH = RESOURCES_DIR / "icons" / "router_help.png"

LOG_DEFAULT_HEIGHT = 170
LOG_MIN_HEIGHT = 80
BROWSER_MIN_HEIGHT = 220


class _GatewayWorker(QThread):
    detected = Signal(str)

    def run(self) -> None:  # noqa: D401 - Qt entry point
        self.detected.emit(detect_default_gateway())


class _LogView(QTextEdit):
    COLORS: ClassVar[dict[str, str]] = {
        "error": "#F87171",
        "warn": "#FBBF24",
        "info": "#60A5FA",
        "ok": "#2DD4BF",
        "plain": "#9CA3AF",
    }

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("LogView")
        self.setReadOnly(True)

    @classmethod
    def classify(cls, line: str) -> str:
        if "[ERR]" in line or "Error" in line or "failed" in line:
            return "error"
        if "[COOKIE]" in line or "[WARN]" in line or "[RETRY" in line:
            return "warn"
        if any(
            tag in line
            for tag in (
                "[CACHE]",
                "[TLS]",
                "[HTTP]",
                "[REDIRECT]",
                "[RESET]",
                "[TARGET]",
                "[GATEWAY]",
            )
        ):
            return "info"
        if any(
            tag in line for tag in ("[200]", "[201]", "[204]", "[302]", "[304]")
        ):
            return "ok"
        return "plain"

    def render_lines(self, lines: list[str]) -> None:
        near_bottom = (
            self.verticalScrollBar().maximum()
            - self.verticalScrollBar().value()
            < 40
        )
        blocks = []
        for line in lines:
            color = self.COLORS[self.classify(line)]
            blocks.append(
                f'<div style="color:{color};white-space:pre-wrap">'
                f"{html.escape(line)}</div>"
            )
        self.setHtml(
            '<div style="font-family:monospace;font-size:12px">'
            + "".join(blocks)
            + "</div>"
        )
        if near_bottom:
            self.verticalScrollBar().setValue(
                self.verticalScrollBar().maximum()
            )


class SettingsDialog(QDialog):
    def __init__(
        self,
        parent: "MainWindow",
        language: str,
        auto_open: bool,
        remember_address: bool,
    ) -> None:
        super().__init__(parent)
        self._parent = parent
        self.setModal(True)
        self.setMinimumWidth(430)

        self._language = QComboBox(self)
        self._language.addItem(gui_text(language, "english"), "en")
        self._language.addItem(gui_text(language, "arabic"), "ar")
        self._language.setCurrentIndex(0 if language == "en" else 1)

        self._auto_open = QCheckBox(self)
        self._auto_open.setChecked(auto_open)
        self._remember = QCheckBox(self)
        self._remember.setChecked(remember_address)
        self._clear_button = QPushButton(self)
        self._clear_button.clicked.connect(self._clear_browser_data)

        form = QFormLayout()
        form.addRow(
            QLabel(gui_text(language, "settings_language")), self._language
        )
        form.addRow(QLabel(gui_text(language, "settings_start")), self._auto_open)
        form.addRow("", self._remember)
        form.addRow("", self._clear_button)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save
            | QDialogButtonBox.StandardButton.Cancel,
            parent=self,
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(buttons)
        self.setWindowTitle(gui_text(language, "settings_title"))
        self._auto_open.setText(gui_text(language, "settings_open_device"))
        self._remember.setText(gui_text(language, "settings_remember"))
        self._clear_button.setText(gui_text(language, "reset_session"))
        self._clear_button.setObjectName("DangerButton")

    def _clear_browser_data(self) -> None:
        # Same effect as the main "Fix stuck login" button: clear the browser
        # session and the bridge's server-side jar.
        self._parent._reset_session()

    def values(self) -> dict:
        return {
            "language": self._language.currentData(),
            "auto_open": self._auto_open.isChecked(),
            "remember_address": self._remember.isChecked(),
        }


class DiagnosticsDialog(QDialog):
    def __init__(self, parent: "MainWindow", rows: list[tuple[str, str]]) -> None:
        super().__init__(parent)
        self.setModal(False)
        self.setMinimumSize(640, 540)
        self.setWindowTitle(gui_text(parent.language, "diagnostics_title"))

        tree = QTreeWidget(self)
        tree.setColumnCount(2)
        tree.setHeaderLabels(["Property", "Value"])
        tree.setRootIsDecorated(False)
        tree.setAlternatingRowColors(True)
        for key, value in rows:
            tree.addTopLevelItem(QTreeWidgetItem([key, value]))
        tree.resizeColumnToContents(0)

        close = QDialogButtonBox(QDialogButtonBox.StandardButton.Close, parent=self)
        close.rejected.connect(self.reject)
        close.accepted.connect(self.accept)

        layout = QVBoxLayout(self)
        layout.addWidget(tree, 1)
        layout.addWidget(close)


class MainWindow(QMainWindow):
    def __init__(
        self,
        runtime: BridgeRuntime,
        runtime_options: RuntimeOptions,
        options: LaunchOptions,
    ) -> None:
        super().__init__()
        self._runtime = runtime
        self._runtime_options = runtime_options
        self._options = options
        self._settings = app_settings()
        self._language = self._initial_language()
        self._last_logs: list[str] = []
        self._stop_reported = False
        self._external_bridge = runtime.process.reused_bridge()
        self._gateway_worker: _GatewayWorker | None = None
        self._auto_open = self._settings.value("ui/auto_open", True, type=bool)
        self._remember_address = self._settings.value(
            "ui/remember_address", False, type=bool
        )
        self._focus_mode = False
        self._was_maximized = False
        self._saved_splitter_sizes: list[int] = []

        self.setWindowIcon(QIcon(str(ICON_PATH)))
        self.setMinimumSize(820, 560)
        self.resize(1280, 880)
        self._build_ui()
        self._build_menus()
        self._restore_geometry()
        self._apply_language(self._language, persist=False)
        self._populate_presets()
        self._sync_target_fields()
        self._refresh_state()

        self._timer = QTimer(self)
        self._timer.setInterval(500)
        self._timer.timeout.connect(self._poll_bridge)
        self._timer.start()

    # ------------------------------------------------------------------ setup
    @property
    def language(self) -> str:
        return self._language

    def _initial_language(self) -> str:
        from app.settings import startup_language

        return startup_language()

    def _tr(self, key: str, **kwargs) -> str:
        value = gui_text(self._language, key)
        if kwargs:
            value = value.format(**kwargs)
        return value

    def _build_ui(self) -> None:
        central = QWidget(self)
        layout = QVBoxLayout(central)
        layout.setContentsMargins(10, 8, 10, 6)
        layout.setSpacing(8)

        # Compact brand header ---------------------------------------------
        self._header = QFrame(central)
        self._header.setObjectName("HeaderCard")
        header_layout = QHBoxLayout(self._header)
        header_layout.setContentsMargins(12, 6, 10, 6)
        header_layout.setSpacing(10)

        icon_label = QLabel(self._header)
        pixmap = QPixmap(str(ICON_PATH))
        if not pixmap.isNull():
            icon_label.setPixmap(
                pixmap.scaled(
                    30,
                    30,
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
            )
        self._title_label = QLabel(self._header)
        self._title_label.setObjectName("BrandLabel")
        self._tagline_label = QLabel(self._header)
        self._tagline_label.setObjectName("BrandSub")
        title_box = QVBoxLayout()
        title_box.setSpacing(0)
        title_box.addWidget(self._title_label)
        title_box.addWidget(self._tagline_label)

        self._language_button = QPushButton(self._header)
        self._language_button.setObjectName("IconButton")
        self._language_button.clicked.connect(self._toggle_language)
        self._settings_button = QPushButton(self._header)
        self._diagnostics_button = QPushButton(self._header)
        self._toggle_log_button = QPushButton(self._header)
        self._toggle_log_button.setCheckable(True)
        self._toggle_log_button.setChecked(False)
        self._toggle_log_button.toggled.connect(self._set_log_visible)
        self._quit_button = QPushButton(self._header)
        self._quit_button.setObjectName("DangerButton")
        self._settings_button.clicked.connect(self._open_settings)
        self._diagnostics_button.clicked.connect(self._open_diagnostics)
        self._quit_button.clicked.connect(self._quit)

        header_layout.addWidget(icon_label)
        header_layout.addLayout(title_box)
        header_layout.addStretch(1)
        for button in (
            self._language_button,
            self._settings_button,
            self._diagnostics_button,
            self._toggle_log_button,
            self._quit_button,
        ):
            header_layout.addWidget(button)
        layout.addWidget(self._header)

        # Compact connection toolbar ---------------------------------------
        self._device_panel = QFrame(central)
        self._device_panel.setObjectName("DevicePanel")
        device_layout = QVBoxLayout(self._device_panel)
        device_layout.setContentsMargins(12, 8, 12, 8)
        device_layout.setSpacing(6)

        row = QHBoxLayout()
        row.setSpacing(6)
        self._address_label = QLabel(self._device_panel)
        self._address_label.setObjectName("SectionLabel")
        self._address_edit = QLineEdit(self._device_panel)
        self._address_edit.setPlaceholderText("192.168.1.1")
        self._address_edit.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        self._address_edit.setMinimumWidth(150)
        self._address_edit.returnPressed.connect(self._connect)
        self._detect_button = QPushButton(self._device_panel)
        self._detect_button.setObjectName("LinkButton")
        self._detect_button.clicked.connect(self._detect_gateway)
        self._preset_combo = QComboBox(self._device_panel)
        self._preset_combo.setMinimumWidth(170)
        self._preset_combo.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self._preset_combo.currentIndexChanged.connect(self._on_preset_changed)
        self._connect_button = QPushButton(self._device_panel)
        self._connect_button.setObjectName("PrimaryButton")
        self._connect_button.clicked.connect(self._connect)
        self._disconnect_button = QPushButton(self._device_panel)
        self._disconnect_button.clicked.connect(self._disconnect)
        self._reset_button = QPushButton(self._device_panel)
        self._reset_button.clicked.connect(self._reset_session)

        row.addWidget(self._address_label)
        row.addWidget(self._address_edit, 2)
        row.addWidget(self._detect_button)
        row.addWidget(self._preset_combo, 1)
        row.addWidget(self._connect_button)
        row.addWidget(self._disconnect_button)
        row.addWidget(self._reset_button)
        device_layout.addLayout(row)

        status_row = QHBoxLayout()
        status_row.setSpacing(10)
        self._status_chip = QLabel(self._device_panel)
        self._status_chip.setObjectName("StatusChip")
        self._target_label = QLabel(self._device_panel)
        self._target_label.setObjectName("HintLabel")
        self._target_label.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )
        self._ports_label = QLabel(self._device_panel)
        self._ports_label.setObjectName("HintLabel")
        self._ports_label.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        status_row.addWidget(self._status_chip)
        status_row.addWidget(self._target_label)
        status_row.addWidget(self._ports_label)
        status_row.addStretch(1)
        device_layout.addLayout(status_row)

        self._banner = QLabel(self._device_panel)
        self._banner.setObjectName("ErrorBanner")
        self._banner.setWordWrap(True)
        self._banner.hide()
        device_layout.addWidget(self._banner)
        layout.addWidget(self._device_panel)

        # Browser-first splitter -------------------------------------------
        self._splitter = QSplitter(Qt.Orientation.Vertical, central)
        self._splitter.setChildrenCollapsible(False)
        self._splitter.setHandleWidth(6)

        self._browser = BrowserWidget(self._splitter)
        self._browser.setMinimumHeight(BROWSER_MIN_HEIGHT)
        self._browser.load_error.connect(self._show_error)
        self._browser.load_finished.connect(self._on_load_finished)
        self._browser.title_changed.connect(self._on_page_title)
        self._browser.url_changed.connect(self._on_page_url)
        self._browser.fullscreen_toggle_requested.connect(self._toggle_fullscreen)
        self._browser.page_fullscreen_requested.connect(self._on_page_fullscreen)
        self._splitter.addWidget(self._browser)

        self._log_panel = QFrame(self._splitter)
        self._log_panel.setObjectName("LogPanel")
        self._log_panel.setMinimumHeight(LOG_MIN_HEIGHT)
        log_layout = QVBoxLayout(self._log_panel)
        log_layout.setContentsMargins(8, 6, 8, 8)
        log_layout.setSpacing(4)
        log_header = QHBoxLayout()
        self._log_label = QLabel(self._log_panel)
        self._log_label.setObjectName("SectionLabel")
        self._clear_log_button = QPushButton(self._log_panel)
        self._clear_log_button.setObjectName("LinkButton")
        self._clear_log_button.clicked.connect(self._clear_logs)
        self._hide_log_button = QPushButton(self._log_panel)
        self._hide_log_button.setObjectName("LinkButton")
        self._hide_log_button.clicked.connect(
            lambda: self._toggle_log_button.setChecked(False)
        )
        log_header.addWidget(self._log_label)
        log_header.addStretch(1)
        log_header.addWidget(self._clear_log_button)
        log_header.addWidget(self._hide_log_button)
        self._log_view = _LogView(self._log_panel)
        log_layout.addLayout(log_header)
        log_layout.addWidget(self._log_view, 1)
        self._splitter.addWidget(self._log_panel)

        self._splitter.setStretchFactor(0, 1)
        self._splitter.setStretchFactor(1, 0)
        self._log_panel.setVisible(False)
        layout.addWidget(self._splitter, 1)
        self.setCentralWidget(central)

        self._status_bridge = QLabel(self)
        self._status_target = QLabel(self)
        self._status_tls = QLabel(self)
        self.statusBar().addWidget(self._status_bridge)
        self.statusBar().addWidget(self._status_target, 1)
        self.statusBar().addPermanentWidget(self._status_tls)

        self._escape_shortcut = QShortcut(QKeySequence(Qt.Key.Key_Escape), self)
        self._escape_shortcut.activated.connect(self._escape_focus_mode)

    def _build_menus(self) -> None:
        self._file_menu = self.menuBar().addMenu("")
        self._settings_action = QAction(self)
        self._settings_action.setShortcut(QKeySequence("Ctrl+,"))
        self._settings_action.triggered.connect(self._open_settings)
        self._quit_action = QAction(self)
        self._quit_action.setShortcut(QKeySequence.StandardKey.Quit)
        self._quit_action.triggered.connect(self._quit)
        self._file_menu.addAction(self._settings_action)
        self._file_menu.addSeparator()
        self._file_menu.addAction(self._quit_action)

        self._view_menu = self.menuBar().addMenu("")
        self._diagnostics_action = QAction(self)
        self._diagnostics_action.setShortcut(QKeySequence("Ctrl+D"))
        self._diagnostics_action.triggered.connect(self._open_diagnostics)
        self._clear_log_action = QAction(self)
        self._clear_log_action.triggered.connect(self._clear_logs)
        self._toggle_log_action = QAction(self)
        self._toggle_log_action.setCheckable(True)
        self._toggle_log_action.setChecked(False)
        self._toggle_log_action.triggered.connect(
            self._toggle_log_button.setChecked
        )
        self._fullscreen_action = QAction(self)
        self._fullscreen_action.setShortcut(QKeySequence(Qt.Key.Key_F11))
        self._fullscreen_action.triggered.connect(self._toggle_fullscreen)
        self._view_menu.addAction(self._diagnostics_action)
        self._view_menu.addAction(self._clear_log_action)
        self._view_menu.addAction(self._toggle_log_action)
        self._view_menu.addAction(self._fullscreen_action)

        self._help_menu = self.menuBar().addMenu("")
        self._about_action = QAction(self)
        self._about_action.triggered.connect(self._about)
        self._help_menu.addAction(self._about_action)

    # ------------------------------------------------------------------ log
    def _set_log_visible(self, visible: bool) -> None:
        if visible:
            self._log_panel.setVisible(True)
            total = max(self._splitter.height(), 400)
            if self._saved_splitter_sizes:
                self._splitter.setSizes(self._saved_splitter_sizes)
            else:
                log_height = min(LOG_DEFAULT_HEIGHT, max(LOG_MIN_HEIGHT, total // 4))
                self._splitter.setSizes([total - log_height, log_height])
        else:
            if self._log_panel.isVisible():
                self._saved_splitter_sizes = self._splitter.sizes()
            self._log_panel.setVisible(False)
        self._toggle_log_action.blockSignals(True)
        self._toggle_log_action.setChecked(visible)
        self._toggle_log_action.blockSignals(False)
        self._toggle_log_button.blockSignals(True)
        self._toggle_log_button.setChecked(visible)
        self._toggle_log_button.blockSignals(False)

    # ------------------------------------------------------------- language
    def _toggle_language(self) -> None:
        self._apply_language("ar" if self._language == "en" else "en")

    def _apply_language(self, language: str, persist: bool = True) -> None:
        self._language = language
        application = QApplication.instance()
        direction = (
            Qt.LayoutDirection.RightToLeft
            if language == "ar"
            else Qt.LayoutDirection.LeftToRight
        )
        if application is not None:
            application.setLayoutDirection(direction)
            apply_theme(application)
        self.setLayoutDirection(direction)

        self.setWindowTitle(self._tr("window_title"))
        self._title_label.setText(self._tr("app_name"))
        self._tagline_label.setText(self._tr("tagline"))
        self._language_button.setText(
            self._tr("english") if language == "ar" else self._tr("arabic")
        )
        self._language_button.setToolTip(self._tr("language"))
        self._settings_button.setText(self._tr("settings"))
        self._diagnostics_button.setText(self._tr("diagnostics"))
        self._toggle_log_button.setText(self._tr("activity_log"))
        self._quit_button.setText(self._tr("quit"))
        self._address_label.setText(self._tr("device_address"))
        self._detect_button.setText(self._tr("detect"))
        self._connect_button.setText(self._tr("connect"))
        self._disconnect_button.setText(self._tr("disconnect"))
        self._reset_button.setText(self._tr("reset_session"))
        self._log_label.setText(self._tr("activity_log"))
        self._clear_log_button.setText(self._tr("clear_logs"))
        self._hide_log_button.setText(self._tr("hide_log"))

        self._file_menu.setTitle(self._menu_title("file", language))
        self._view_menu.setTitle(self._menu_title("view", language))
        self._help_menu.setTitle(self._menu_title("help", language))
        self._settings_action.setText(self._tr("settings"))
        self._quit_action.setText(self._tr("quit"))
        self._diagnostics_action.setText(self._tr("diagnostics"))
        self._clear_log_action.setText(self._tr("clear_logs"))
        self._toggle_log_action.setText(self._tr("activity_log"))
        self._fullscreen_action.setText(self._tr("fullscreen"))
        self._about_action.setText(self._tr("about"))

        self._browser.set_texts(
            self._tr("back"),
            self._tr("forward"),
            self._tr("reload"),
            self._tr("home"),
            self._tr("browser_hint"),
            self._tr("fullscreen"),
        )
        self._populate_presets()
        self._refresh_status_texts()
        if self._last_logs:
            self._log_view.render_lines(self._last_logs)
        if persist:
            self._settings.setValue("ui/language", language)

    @staticmethod
    def _menu_title(menu: str, language: str) -> str:
        arabic = {"file": "ملف", "view": "عرض", "help": "مساعدة"}
        english = {"file": "File", "view": "View", "help": "Help"}
        return (arabic if language == "ar" else english)[menu]

    def _refresh_status_texts(self) -> None:
        if self._runtime is None:
            self._set_status(False)
            return
        running = not self._runtime.process.stop_signal().is_set()
        self._set_status(running)

    # ---------------------------------------------------------------- presets
    def _populate_presets(self) -> None:
        current = self._preset_combo.currentData()
        snapshot_preset = None
        if self._runtime is not None and self._runtime.server is not None:
            snapshot_preset = self._runtime.server.snapshot().preset
        self._preset_combo.blockSignals(True)
        self._preset_combo.clear()
        for preset in BUILTIN_PRESETS:
            name = gui_text(self._language, f"preset_{preset.id}_name")
            self._preset_combo.addItem(name, preset.id)
        wanted = current or snapshot_preset or self._options.preset or "auto"
        index = self._preset_combo.findData(wanted)
        self._preset_combo.setCurrentIndex(index if index >= 0 else 0)
        self._preset_combo.blockSignals(False)
        self._on_preset_changed()

    def _on_preset_changed(self) -> None:
        preset_id = self._preset_combo.currentData() or "auto"
        help_text = gui_text(self._language, f"preset_{preset_id}_help")
        self._preset_combo.setToolTip(help_text)
        self._preset_combo.setStatusTip(help_text)

    # ----------------------------------------------------------------- device
    def _sync_target_fields(self) -> None:
        if self._runtime is None or self._runtime.server is None:
            return
        snapshot = self._runtime.server.snapshot()
        self._address_edit.setText(snapshot.target)
        index = self._preset_combo.findData(snapshot.preset)
        if index >= 0:
            self._preset_combo.blockSignals(True)
            self._preset_combo.setCurrentIndex(index)
            self._preset_combo.blockSignals(False)
            self._on_preset_changed()
        self._target_label.setText(snapshot.resolved_target)
        self._target_label.setToolTip(snapshot.resolved_target)
        self._ports_label.setText(
            f"{self._tr('proxy_port')}: {snapshot.proxy_port}   "
            f"{self._tr('control_port')}: {self._runtime.process.control_port()}"
        )

    def _detect_gateway(self) -> None:
        self._detect_button.setEnabled(False)
        worker = _GatewayWorker(self)
        self._gateway_worker = worker

        def on_detected(gateway: str) -> None:
            self._address_edit.setText(gateway)
            self._show_ok(self._tr("gateway_detected", gateway=gateway))
            self._detect_button.setEnabled(True)
            worker.deleteLater()

        worker.detected.connect(on_detected)
        worker.start()

    def _connect(self) -> None:
        address = self._address_edit.text().strip()
        preset_id = self._preset_combo.currentData() or "auto"
        if not address:
            self._show_error(self._tr("invalid_address"))
            return
        if self._runtime is None:
            if not self._start_runtime():
                return
        if (
            self._external_bridge
            or self._runtime is None
            or self._runtime.server is None
        ):
            # Attached to a bridge we do not own: browsing only.
            if self._runtime is not None:
                self._browser.load_device_root(self._runtime.process.proxy_port())
            return
        try:
            self._runtime.server.update_target(address, preset_id)
        except SelfTargetBlockedError:
            self._show_error(self._tr("self_address"))
            return
        except TargetValidationError:
            self._show_error(self._tr("invalid_address"))
            return
        self._hide_banner()
        if self._remember_address:
            self._settings.setValue("device/last_target", address)
            self._settings.setValue("device/last_preset", preset_id)
        self._sync_target_fields()
        self._browser.load_device_root(self._runtime.process.proxy_port())

    def _start_runtime(self) -> bool:
        runtime = BridgeRuntime(self._runtime_options)
        try:
            started = runtime.start()
        except OSError as error:
            self._show_error(str(error))
            return False
        self._runtime = runtime
        self._stop_reported = False
        if not started:
            self._external_bridge = True
            self._show_ok(
                self._tr(
                    "already_running_text", url=runtime.process.opener_url()
                )
            )
        else:
            self._external_bridge = False
        self._refresh_state()
        return True

    def _disconnect(self) -> None:
        if self._runtime is not None:
            self._runtime.shutdown()
            self._runtime = None
        self._external_bridge = False
        self._set_status(False)
        self._browser.show_message_page(
            self._tr("not_connected"), self._tr("browser_hint")
        )

    def _reset_session(self) -> None:
        if self._runtime is None or self._runtime.server is None:
            self._show_error(self._tr("connect_first"))
            return
        self._runtime.server.profile.reset()
        self._runtime.server.append_log(
            "[RESET] Cleared session cookies, browser auth state, and static cache"
        )
        self.clear_browser_session()
        self._show_ok(self._tr("session_reset"))

    def clear_browser_session(self) -> None:
        self._browser.clear_session_data()

    def open_device_page(self) -> None:
        if self._runtime is None or self._runtime.server is None:
            return
        if self._auto_open:
            self._browser.load_device_root(self._runtime.process.proxy_port())

    # ------------------------------------------------------------------ state
    def _poll_bridge(self) -> None:
        if self._runtime is None or self._runtime.server is None:
            return
        process = self._runtime.process
        server = self._runtime.server
        snapshot = server.snapshot()
        if snapshot.logs != self._last_logs:
            self._last_logs = list(snapshot.logs)
            self._log_view.render_lines(self._last_logs)
        tls = snapshot.tls
        if tls.protocol and tls.protocol != "—":
            tls_line = f"{tls.transport} ({tls.protocol})"
            if tls.cipher_suite:
                tls_line += f" · {tls.cipher_suite}"
            if tls.peer_key_bits:
                tls_line += f" · {tls.peer_key_bits}"
        else:
            tls_line = "Idle"
        self._status_tls.setText(tls_line)
        self._status_target.setText(snapshot.resolved_target)

        if process.stop_signal().is_set():
            if not self._stop_reported:
                reason = process.stop_reason()
                if reason is not None:
                    self._show_error(f"{self._tr('bridge_error')}: {reason}")
                self._stop_reported = True
            self._set_status(False)

    def _refresh_state(self) -> None:
        if self._runtime is None:
            self._set_status(False)
            return
        if self._runtime.server is not None:
            self._sync_target_fields()
            self._status_target.setText(
                self._runtime.server.snapshot().resolved_target
            )
        self._refresh_status_texts()

    def _set_status(self, running: bool) -> None:
        self._status_chip.setText(
            self._tr("running") if running else self._tr("stopped")
        )
        self._status_chip.setProperty("running", "true" if running else "false")
        self._status_chip.style().unpolish(self._status_chip)
        self._status_chip.style().polish(self._status_chip)
        self._status_bridge.setText(
            self._tr("bridge_status")
            + ": "
            + (self._tr("running") if running else self._tr("stopped"))
        )
        self._disconnect_button.setEnabled(running)
        self._connect_button.setEnabled(True)

    def _show_error(self, message: str) -> None:
        self._banner.setObjectName("ErrorBanner")
        self._banner.style().unpolish(self._banner)
        self._banner.style().polish(self._banner)
        self._banner.setText(message)
        self._banner.show()

    def _show_ok(self, message: str) -> None:
        self._banner.setObjectName("OkBanner")
        self._banner.style().unpolish(self._banner)
        self._banner.style().polish(self._banner)
        self._banner.setText(message)
        self._banner.show()

    def _hide_banner(self) -> None:
        self._banner.hide()

    def _on_load_finished(self, ok: bool) -> None:
        if not ok:
            self._show_error(self._tr("browser_load_failed"))

    def _on_page_title(self, title: str) -> None:
        # The window title stays the product name; the page title is surfaced
        # as a tooltip on the browser address instead.
        if title:
            self._browser.setToolTip(title)

    def _on_page_url(self, url: str) -> None:
        self._status_target.setToolTip(url)

    # ------------------------------------------------------------- fullscreen
    def _toggle_fullscreen(self) -> None:
        if self._focus_mode:
            self._exit_focus_mode()
        else:
            self._enter_focus_mode()

    def _enter_focus_mode(self) -> None:
        if self._focus_mode:
            return
        self._focus_mode = True
        self._was_maximized = self.isMaximized()
        self._header.hide()
        self._device_panel.hide()
        self._log_panel.hide()
        self.statusBar().hide()
        self.menuBar().hide()
        self._browser.set_fullscreen_state(True)
        self.showFullScreen()

    def _exit_focus_mode(self) -> None:
        if not self._focus_mode:
            return
        self._focus_mode = False
        self.showNormal()
        if self._was_maximized:
            self.showMaximized()
        self._header.show()
        self._device_panel.show()
        self.statusBar().show()
        self.menuBar().show()
        self._log_panel.setVisible(self._toggle_log_button.isChecked())
        self._browser.set_fullscreen_state(False)

    def _escape_focus_mode(self) -> None:
        if self._focus_mode:
            self._exit_focus_mode()

    def _on_page_fullscreen(self, enabled: bool) -> None:
        if enabled:
            self._enter_focus_mode()
        else:
            self._exit_focus_mode()

    # ------------------------------------------------------------------ actions
    def _clear_logs(self) -> None:
        if self._runtime is not None and self._runtime.server is not None:
            self._runtime.server.clear_logs()
            self._show_ok(self._tr("logs_cleared"))
        self._last_logs = []
        self._log_view.render_lines([])

    def _open_settings(self) -> None:
        dialog = SettingsDialog(
            self, self._language, self._auto_open, self._remember_address
        )
        if dialog.exec() == QDialog.DialogCode.Accepted:
            values = dialog.values()
            self._auto_open = values["auto_open"]
            self._remember_address = values["remember_address"]
            self._settings.setValue("ui/auto_open", self._auto_open)
            self._settings.setValue("ui/remember_address", self._remember_address)
            if values["language"] != self._language:
                self._apply_language(values["language"])

    def _open_diagnostics(self) -> None:
        rows: list[tuple[str, str]] = []
        if self._runtime is not None and self._runtime.server is not None:
            snapshot = self._runtime.server.snapshot()
            tls = snapshot.tls
            rows.extend(
                [
                    ("Target", snapshot.target),
                    ("Resolved target", snapshot.resolved_target),
                    ("Preset", snapshot.preset),
                    ("Detected gateway", snapshot.detected_gateway),
                    ("Device port", str(snapshot.proxy_port)),
                    ("Control port", str(self._runtime.process.control_port())),
                    ("Max sockets", str(snapshot.max_sockets)),
                    ("Session cookies", str(snapshot.cookie_count)),
                    ("Cached assets", str(snapshot.cached_assets)),
                    ("TLS transport", tls.transport),
                    ("TLS protocol", tls.protocol),
                    ("TLS cipher", tls.cipher_suite or "—"),
                    ("Peer subject", tls.peer_subject or "—"),
                    ("Peer key", tls.peer_key_bits or "—"),
                    ("Certificate not before", tls.cert_not_before or "—"),
                    ("Certificate not after", tls.cert_not_after or "—"),
                    ("Certificate expired", str(tls.cert_expired)),
                ]
            )
        browser_url = self._browser.current_url().toString()
        rows.append(("Browser URL", browser_url or "about:blank"))
        capabilities = backend_capabilities()
        rows.extend(
            [
                ("Python", capabilities.get("python", "")),
                ("OpenSSL", capabilities.get("openssl", "")),
                ("TLS 1.0–1.3", "supported"),
                ("SSLv3", "unsupported"),
                (
                    "RC4",
                    "available"
                    if capabilities.get("rc4")
                    else "unavailable in this OpenSSL build",
                ),
                (
                    "3DES",
                    "available"
                    if capabilities.get("3des")
                    else "unavailable in this OpenSSL build",
                ),
                (
                    "Finite-field DHE-RSA",
                    "supported"
                    if capabilities.get("finite_field_dhe")
                    else "unsupported",
                ),
                (
                    "Legacy server connect",
                    str(capabilities.get("legacy_server_connect")),
                ),
                ("Cipher count", str(capabilities.get("cipher_count", 0))),
            ]
        )
        dialog = DiagnosticsDialog(self, rows)
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        dialog.show()

    def _about(self) -> None:
        box = QMessageBox(self)
        box.setWindowTitle(self._tr("about"))
        box.setIconPixmap(QPixmap(str(ICON_PATH)))
        box.setText(self._tr("about_text"))
        box.exec()

    def _quit(self) -> None:
        box = QMessageBox(self)
        box.setWindowTitle(self._tr("quit_confirm_title"))
        box.setText(self._tr("quit_confirm_text"))
        box.setIcon(QMessageBox.Icon.Question)
        box.setStandardButtons(
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
        )
        box.setDefaultButton(QMessageBox.StandardButton.No)
        if box.exec() == QMessageBox.StandardButton.Yes:
            QApplication.quit()

    # --------------------------------------------------------------- geometry
    def _restore_geometry(self) -> None:
        geometry = self._settings.value("window/geometry")
        if geometry is not None:
            self.restoreGeometry(geometry)

    def _save_geometry(self) -> None:
        self._settings.setValue("window/geometry", self.saveGeometry())

    def shutdown(self) -> None:
        self._timer.stop()
        if self._runtime is not None:
            self._runtime.shutdown()
        self._browser.shutdown()

    def closeEvent(self, event) -> None:  # noqa: N802 - Qt override
        self._save_geometry()
        self.shutdown()
        event.accept()
