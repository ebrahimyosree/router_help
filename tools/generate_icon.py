#!/usr/bin/env python3
"""Generate router_help PNG/ICO icon assets from the SVG source.

Run from the project root with a Qt-capable Python:

    QT_QPA_PLATFORM=offscreen python tools/generate_icon.py
"""

from __future__ import annotations

import struct
from pathlib import Path

from PySide6.QtCore import QBuffer, QIODevice, Qt
from PySide6.QtGui import QGuiApplication, QImage, QPainter
from PySide6.QtSvg import QSvgRenderer

ROOT = Path(__file__).resolve().parent.parent
ICON_DIR = ROOT / "resources" / "icons"
ICO_SIZES = (16, 24, 32, 48, 64, 128, 256)


def render_png(renderer: QSvgRenderer, size: int) -> bytes:
    image = QImage(size, size, QImage.Format.Format_ARGB32)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    renderer.render(painter)
    painter.end()

    buffer = QBuffer()
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    image.save(buffer, "PNG")
    return bytes(buffer.data())


def build_ico(images: list[tuple[int, bytes]]) -> bytes:
    header = struct.pack("<HHH", 0, 1, len(images))
    offset = 6 + 16 * len(images)
    entries = bytearray()
    payload = bytearray()
    for size, data in images:
        dimension = 0 if size >= 256 else size
        entries += struct.pack(
            "<BBBBHHII", dimension, dimension, 0, 0, 1, 32, len(data), offset
        )
        offset += len(data)
        payload += data
    return header + bytes(entries) + bytes(payload)


def main() -> None:
    _app = QGuiApplication([])
    renderer = QSvgRenderer(str(ICON_DIR / "router_help.svg"))
    if not renderer.isValid():
        raise SystemExit("router_help.svg failed to load")

    (ICON_DIR / "router_help.png").write_bytes(render_png(renderer, 256))
    (ICON_DIR / "router_help.ico").write_bytes(
        build_ico([(size, render_png(renderer, size)) for size in ICO_SIZES])
    )
    print("wrote", ICON_DIR / "router_help.png", "and", ICON_DIR / "router_help.ico")


if __name__ == "__main__":
    main()
