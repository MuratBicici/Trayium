"""python tools/make_icon.py   ->   src/trayium/icon.png and packaging/trayium.ico"""

import struct
import sys
from pathlib import Path

from PySide6.QtCore import QBuffer, QIODevice, QRectF, Qt
from PySide6.QtGui import QColor, QGuiApplication, QImage, QLinearGradient, QPainter

HERE = Path(__file__).resolve().parent.parent


def gradient(x1, y1, x2, y2, first, last):
    g = QLinearGradient(x1, y1, x2, y2)
    g.setColorAt(0, QColor(first))
    g.setColorAt(1, QColor(last))
    return g


def draw(size: int) -> QImage:
    image = QImage(size, size, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(Qt.GlobalColor.transparent)
    p = QPainter(image)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.scale(size / 256, size / 256)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(gradient(0, 0, 256, 256, "#2a2f52", "#12141f"))
    p.drawRoundedRect(QRectF(8, 8, 240, 240), 58, 58)
    # four icons in a tray, two of them lit
    for i, (first, last) in enumerate((("#949edb", "#c9b2ee"), ("#ba94db", "#f4c6d7"), (None, None), (None, None))):
        x, y = 62 + (i % 2) * 74, 62 + (i // 2) * 74
        if first:
            p.setBrush(gradient(x, y, x + 58, y + 58, first, last))
        else:
            p.setBrush(QColor(255, 255, 255, 40))
        p.drawRoundedRect(QRectF(x, y, 58, 58), 18, 18)
    p.end()
    return image


def png(size: int) -> bytes:
    buffer = QBuffer()
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    draw(size).save(buffer, "PNG")
    return bytes(buffer.data().data())


app = QGuiApplication(sys.argv)
draw(256).save(str(HERE / "src" / "trayium" / "icon.png"))
sizes = [16, 20, 24, 32, 40, 48, 64, 128, 256]
pictures = [png(size) for size in sizes]
header, offset = struct.pack("<HHH", 0, 1, len(sizes)), 6 + 16 * len(sizes)
for size, data in zip(sizes, pictures, strict=True):
    header += struct.pack("<BBBBHHII", size % 256, size % 256, 0, 0, 1, 32, len(data), offset)
    offset += len(data)
(HERE / "packaging" / "trayium.ico").write_bytes(header + b"".join(pictures))
