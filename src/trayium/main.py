"""Puts the engine, the tray helper and the window together."""

from pathlib import Path
from typing import ClassVar

from iumkit.manifest import Manifest
from iumkit.module import Module, run
from iumkit.paths import module_root
from PySide6.QtCore import QRect
from PySide6.QtGui import QCursor, QGuiApplication

from .icons import HelperProcess, Tray

HERE = Path(__file__).resolve().parent
WIDTH, HEIGHT = 340, 470  # room for the card of five columns, its question and the name under the lowest icon


def place(anchor: QRect, screen: QRect) -> tuple[QRect, dict]:
    """Where the window goes: under (or over) the anchor, on the side of the screen that is closer. Both in the same coordinates."""
    below = anchor.center().y() > screen.center().y()
    left = max(screen.left(), min(anchor.center().x() - WIDTH // 2, screen.right() + 1 - WIDTH))
    top = screen.bottom() + 1 - HEIGHT if below else screen.top()
    return QRect(left, top, WIDTH, HEIGHT), {"fromBottom": below, "pointX": anchor.center().x() - left}


class Trayium(Module):
    defaults: ClassVar[dict] = {"shortcut": "ctrl+alt+u", "order": [], "size": "normal", "middle_close": True}

    def __init__(self, qt, manifest=None, folder=HERE, host=None, start=HelperProcess, tray_class: str = "") -> None:
        super().__init__(qt, manifest or Manifest.load(HERE / "module.json"), folder, host=host)
        self.tray_icons = Tray(self.settings, module_root(self.manifest.id) / "helper.log", start=start, tray_class=tray_class)
        self.tray_icons.start()

    def context(self):
        return {"tray": self.tray_icons, "trayium": self}

    def area(self, command: str):
        if self.anchor is not None:  # the bar piece that was clicked
            screen = QGuiApplication.screenAt(self.anchor.center()) or QGuiApplication.primaryScreen()
            return place(self.anchor, screen.availableGeometry())
        screen = QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen()
        free = screen.availableGeometry()
        if command == "here":  # for a bar or another program that has its own button
            return place(QRect(QCursor.pos(), QCursor.pos()), free)
        icon = self.tray.geometry() if self.tray else QRect()
        if icon.isValid() and screen.geometry().contains(icon.center()):
            return place(icon, free)
        corner = free.bottomRight()
        return place(QRect(corner, corner), free)

    def stop(self) -> None:
        self.tray_icons.stop()
        super().stop()


def main() -> int:
    return run(Trayium, HERE)
