"""router_help visual theme.

A single professional dark desktop design (the product brief asks for a
consistent dark UI) built around the brand palette:

    background #15171D · surface #1E222B · panel #252A35
    accent #8B5CF6 (purple) · secondary accent #2DD4BF (teal)
    text #F3F4F6 · muted #9CA3AF · border #343A46
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication

BACKGROUND = "#15171D"
SURFACE = "#1E222B"
PANEL = "#252A35"
ACCENT = "#8B5CF6"
ACCENT_HOVER = "#7C3AED"
ACCENT_SOFT = "#A78BFA"
TEAL = "#2DD4BF"
TEXT = "#F3F4F6"
MUTED = "#9CA3AF"
BORDER = "#343A46"
INPUT_BG = "#1A1D24"
LOG_BG = "#12141A"
DANGER = "#F87171"

ICON_DIR = Path(__file__).resolve().parent.parent / "resources" / "icons"


def _icon_url(name: str) -> str:
    return (ICON_DIR / name).as_posix()


def build_stylesheet() -> str:
    chevron = _icon_url("chevron-down.svg")
    check = _icon_url("check.svg")
    return f"""
    * {{ outline: none; }}
    QMainWindow, QDialog {{ background: {BACKGROUND}; }}
    QWidget {{
        color: {TEXT};
        font-family: "Inter", "Segoe UI", "SF Pro Display", "Noto Sans", sans-serif;
        font-size: 13px;
    }}
    QLabel {{ background: transparent; }}
    QLabel#TitleLabel {{ font-size: 18px; font-weight: 700; }}
    QLabel#BrandLabel {{ font-size: 17px; font-weight: 700; letter-spacing: 0.3px; }}
    QLabel#BrandSub {{ color: {MUTED}; font-size: 10px; }}
    QLabel#TaglineLabel {{ color: {MUTED}; font-size: 11px; }}
    QLabel#SectionLabel {{ color: {MUTED}; font-size: 11px; font-weight: 600;
        letter-spacing: 0.8px; text-transform: uppercase; }}
    QLabel#HintLabel {{ color: {MUTED}; font-size: 12px; }}
    QLabel#StatusChip {{
        border-radius: 10px; padding: 3px 10px; font-weight: 600; font-size: 11px;
        background: #2A2E38; color: {MUTED}; border: 1px solid {BORDER};
    }}
    QLabel#StatusChip[running="true"] {{
        background: rgba(45, 212, 191, 0.12); color: {TEAL};
        border: 1px solid rgba(45, 212, 191, 0.45);
    }}
    QLabel#ErrorBanner {{
        background: rgba(248, 113, 113, 0.10); color: {DANGER};
        border: 1px solid rgba(248, 113, 113, 0.45);
        border-radius: 8px; padding: 7px 10px;
    }}
    QLabel#OkBanner {{
        background: rgba(45, 212, 191, 0.08); color: {TEAL};
        border: 1px solid rgba(45, 212, 191, 0.35);
        border-radius: 8px; padding: 7px 10px;
    }}
    QFrame#HeaderCard, QFrame#DevicePanel, QFrame#BrowserPanel, QFrame#LogPanel {{
        background: {SURFACE}; border: 1px solid {BORDER}; border-radius: 12px;
    }}
    QPushButton {{
        background: {PANEL}; color: {TEXT}; border: 1px solid {BORDER};
        border-radius: 8px; padding: 5px 12px; min-height: 20px;
    }}
    QPushButton:hover {{ background: #2C323E; border-color: {ACCENT}; }}
    QPushButton:pressed {{ background: #222630; }}
    QPushButton:checked {{
        background: rgba(139, 92, 246, 0.14); border-color: {ACCENT};
        color: {ACCENT_SOFT};
    }}
    QPushButton:disabled {{ color: #6B7280; border-color: #2A2F3A; background: {SURFACE}; }}
    QPushButton#PrimaryButton {{
        background: {ACCENT}; color: #FFFFFF; border: 1px solid {ACCENT};
        font-weight: 600;
    }}
    QPushButton#PrimaryButton:hover {{ background: {ACCENT_HOVER}; border-color: {ACCENT_HOVER}; }}
    QPushButton#PrimaryButton:disabled {{
        background: #3B2F5E; border-color: #3B2F5E; color: {ACCENT_SOFT};
    }}
    QPushButton#DangerButton {{ color: {DANGER}; border-color: #4A2A2E; }}
    QPushButton#DangerButton:hover {{
        background: rgba(248, 113, 113, 0.12); border-color: {DANGER};
    }}
    QPushButton#IconButton, QPushButton#NavButton {{
        padding: 0; min-width: 28px; max-width: 28px;
        min-height: 26px; max-height: 26px; border-radius: 7px;
        background: transparent; border: 1px solid transparent;
    }}
    QPushButton#NavButton:hover {{ background: {PANEL}; border-color: {BORDER}; }}
    QPushButton#NavButton:disabled {{ background: transparent; }}
    QPushButton#LinkButton {{
        background: transparent; border: none; color: {ACCENT};
        padding: 2px; text-decoration: none;
    }}
    QPushButton#LinkButton:hover {{ color: {ACCENT_SOFT}; text-decoration: underline; }}
    QLineEdit, QComboBox, QSpinBox {{
        background: {INPUT_BG}; border: 1px solid {BORDER}; border-radius: 8px;
        padding: 5px 10px; min-height: 20px;
        selection-background-color: {ACCENT}; selection-color: #FFFFFF;
    }}
    QLineEdit:hover, QComboBox:hover {{ border-color: #444B59; }}
    QLineEdit:focus, QComboBox:focus {{ border-color: {ACCENT}; }}
    QLineEdit#AddressDisplay {{
        font-family: "JetBrains Mono", "Cascadia Mono", monospace;
        color: {MUTED}; background: #161920;
    }}
    QComboBox::drop-down {{ border: none; width: 24px; }}
    QComboBox::down-arrow {{ image: url({chevron}); width: 12px; height: 12px; }}
    QComboBox QAbstractItemView {{
        background: {SURFACE}; border: 1px solid {BORDER}; border-radius: 8px;
        selection-background-color: {ACCENT}; selection-color: #FFFFFF; padding: 4px;
    }}
    QCheckBox {{ spacing: 8px; }}
    QCheckBox::indicator {{
        width: 16px; height: 16px; border-radius: 4px;
        border: 1px solid #4B5563; background: {INPUT_BG};
    }}
    QCheckBox::indicator:hover {{ border-color: {ACCENT}; }}
    QCheckBox::indicator:checked {{
        background: {TEAL}; border-color: {TEAL}; image: url({check});
    }}
    QTextEdit#LogView {{
        background: {LOG_BG}; border: 1px solid {BORDER}; border-radius: 8px;
        font-family: "JetBrains Mono", "Cascadia Mono", monospace;
        font-size: 12px; padding: 4px;
    }}
    QProgressBar#LoadProgress {{ max-height: 2px; border: none; background: transparent; }}
    QProgressBar#LoadProgress::chunk {{ background: {TEAL}; }}
    QStatusBar {{ background: {SURFACE}; border-top: 1px solid {BORDER}; color: {MUTED}; }}
    QStatusBar QLabel {{ color: {MUTED}; font-size: 11px; padding: 0 6px; }}
    QMenuBar {{ background: {BACKGROUND}; border-bottom: 1px solid {BORDER}; }}
    QMenuBar::item {{ padding: 4px 10px; background: transparent; }}
    QMenuBar::item:selected {{ background: {PANEL}; border-radius: 6px; }}
    QMenu {{ background: {SURFACE}; border: 1px solid {BORDER}; border-radius: 8px; padding: 4px; }}
    QMenu::item {{ padding: 5px 22px; border-radius: 6px; }}
    QMenu::item:selected {{ background: {ACCENT}; color: #FFFFFF; }}
    QMenu::separator {{ height: 1px; background: {BORDER}; margin: 4px 8px; }}
    QToolTip {{
        background: {PANEL}; color: {TEXT}; border: 1px solid {BORDER};
        padding: 4px 8px; border-radius: 6px;
    }}
    QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
    QScrollBar::handle:vertical {{
        background: #3A4150; border-radius: 4px; min-height: 28px;
    }}
    QScrollBar::handle:vertical:hover {{ background: #4B5563; }}
    QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; width: 0; }}
    QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 2px; }}
    QScrollBar::handle:horizontal {{
        background: #3A4150; border-radius: 4px; min-width: 28px;
    }}
    QSplitter::handle {{ background: transparent; }}
    QSplitter::handle:hover {{ background: {ACCENT}; }}
    QSplitter::handle:vertical {{ height: 6px; }}
    QTreeWidget {{
        background: {INPUT_BG}; border: 1px solid {BORDER}; border-radius: 8px;
        alternate-background-color: {SURFACE};
    }}
    QTreeWidget::item {{ padding: 3px; }}
    QTreeWidget::item:selected {{ background: {ACCENT}; color: #FFFFFF; }}
    QHeaderView::section {{
        background: {PANEL}; color: {MUTED}; border: none;
        border-bottom: 1px solid {BORDER}; padding: 5px;
    }}
    QDialogButtonBox QPushButton {{ min-width: 80px; }}
    """


def build_palette() -> QPalette:
    palette = QPalette()
    palette.setColor(QPalette.ColorRole.Window, QColor(BACKGROUND))
    palette.setColor(QPalette.ColorRole.WindowText, QColor(TEXT))
    palette.setColor(QPalette.ColorRole.Base, QColor(INPUT_BG))
    palette.setColor(QPalette.ColorRole.AlternateBase, QColor(SURFACE))
    palette.setColor(QPalette.ColorRole.Text, QColor(TEXT))
    palette.setColor(QPalette.ColorRole.Button, QColor(PANEL))
    palette.setColor(QPalette.ColorRole.ButtonText, QColor(TEXT))
    palette.setColor(QPalette.ColorRole.Highlight, QColor(ACCENT))
    palette.setColor(QPalette.ColorRole.HighlightedText, QColor("#FFFFFF"))
    palette.setColor(QPalette.ColorRole.ToolTipBase, QColor(PANEL))
    palette.setColor(QPalette.ColorRole.ToolTipText, QColor(TEXT))
    palette.setColor(QPalette.ColorRole.PlaceholderText, QColor(MUTED))
    palette.setColor(QPalette.ColorRole.Link, QColor(TEAL))
    return palette


def apply_theme(app: QApplication) -> None:
    app.setStyle("Fusion")
    app.setPalette(build_palette())
    app.setStyleSheet(build_stylesheet())
