"""The real helper in a process of its own, under a window class of another name: it does not take the tray from Explorer.

This test gives the helper an icon the way programs do, sees it arrive in the list, clicks it and takes it away. Nothing is shown on the screen.
"""

import base64
import ctypes
import sys
import time
from ctypes import wintypes as w

import pytest
from PySide6.QtCore import QCoreApplication
from PySide6.QtGui import QImage

from trayium import helper
from trayium.icons import Tray

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Windows only")
TEST_CLASS = "IumTrayiumTest"
CALLBACK = 0x8000 + 42


class Store:
    def __init__(self):
        self.values = {"order": []}

    def get(self, key):
        return self.values[key]

    def set(self, key, value):
        self.values[key] = value


class Program:
    """A program with a tray icon: a message-only window that writes down what it gets."""

    def __init__(self) -> None:
        u = self.u = ctypes.WinDLL("user32", use_last_error=True)
        L, P = ctypes.c_ssize_t, ctypes.c_size_t
        proc_type = ctypes.WINFUNCTYPE(L, w.HWND, w.UINT, P, L)
        u.DefWindowProcW.argtypes, u.DefWindowProcW.restype = [w.HWND, w.UINT, P, L], L
        u.CreateWindowExW.argtypes = [w.DWORD, w.LPCWSTR, w.LPCWSTR, w.DWORD] + [ctypes.c_int] * 4 + [w.HWND, w.HMENU, w.HINSTANCE, w.LPVOID]
        u.CreateWindowExW.restype = w.HWND
        u.SendMessageW.argtypes, u.SendMessageW.restype = [w.HWND, w.UINT, P, L], L
        u.FindWindowW.argtypes, u.FindWindowW.restype = [w.LPCWSTR, w.LPCWSTR], w.HWND
        u.LoadIconW.argtypes, u.LoadIconW.restype = [w.HINSTANCE, ctypes.c_void_p], w.HICON
        u.DestroyWindow.argtypes = [w.HWND]
        self.got: list[tuple[int, int, int]] = []

        def proc(hwnd, message, wparam, lparam):
            if message == CALLBACK:
                self.got.append((message, wparam, lparam))
                return 0
            return u.DefWindowProcW(hwnd, message, wparam, lparam)

        self._proc = proc_type(proc)

        class WndClass(ctypes.Structure):
            _fields_ = [("style", w.UINT), ("proc", proc_type), ("a", ctypes.c_int), ("b", ctypes.c_int), ("instance", w.HINSTANCE), ("icon", w.HICON),
                        ("cursor", w.HANDLE), ("background", w.HBRUSH), ("menu", w.LPCWSTR), ("name", w.LPCWSTR)]

        u.RegisterClassW.argtypes = [ctypes.POINTER(WndClass)]
        u.RegisterClassW(ctypes.byref(WndClass(proc=self._proc, name="IumTrayiumTestProgram")))
        self.hwnd = u.CreateWindowExW(0, "IumTrayiumTestProgram", "", 0, 0, 0, 0, 0, w.HWND(-3), None, None, None)  # HWND_MESSAGE
        assert self.hwnd
        self.picture = u.LoadIconW(None, ctypes.c_void_p(32512))  # IDI_APPLICATION

    def tell(self, op: int, flags: int, tip: str = "", version: int = 0) -> int:
        data = helper.TrayData(signature=0x34753423, op=op)
        data.icon.size, data.icon.hwnd, data.icon.uid, data.icon.flags = ctypes.sizeof(helper.IconData), self.hwnd, 5, flags
        data.icon.message, data.icon.hicon, data.icon.version = CALLBACK, self.picture or 0, version
        for i, char in enumerate(tip):
            data.icon.tip[i] = ord(char)
        raw = ctypes.create_string_buffer(bytes(data))
        copy = helper.CopyData(kind=1, size=len(bytes(data)), data=ctypes.cast(raw, ctypes.c_void_p))
        tray = self.u.FindWindowW(TEST_CLASS, None)
        assert tray, "the helper's window is not there"
        return self.u.SendMessageW(tray, 0x4A, self.hwnd, ctypes.addressof(copy))

    def close(self) -> None:
        self.u.DestroyWindow(self.hwnd)


def wait(app, until, seconds=10.0) -> bool:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        app.processEvents()
        if until():
            return True
        time.sleep(0.01)
    return False


def test_an_icon_comes_is_clicked_and_goes():
    app = QCoreApplication.instance() or QCoreApplication([])
    tray = Tray(Store(), tray_class=TEST_CLASS)
    tray.start()
    program = Program()
    try:
        assert wait(app, lambda: program.u.FindWindowW(TEST_CLASS, None))
        program.tell(helper.NIM_ADD, helper.NIF_MESSAGE | helper.NIF_ICON | helper.NIF_TIP, tip="Ses %50")
        program.tell(helper.NIM_SETVERSION, 0, version=4)
        assert wait(app, lambda: tray.model.rows and tray._by_key[tray.model.rows[0]["key"]].get("version") == 4)
        [row] = tray.model.rows
        assert row["tip"] == "Ses %50" and row["image"].startswith("data:image/png;base64,")
        assert row["key"].endswith("python.exe#1") and not row["closable"]  # this test's own process
        assert tray.order == [row["key"]]

        tray.click(row["key"], "left")  # version 4: button down, up and NIN_SELECT, with the place in wParam
        assert [lparam & 0xFFFF for _, _, lparam in program.got] == [0x0201, 0x0202, 0x0400]
        assert all(lparam >> 16 == 5 for _, _, lparam in program.got)
        program.got.clear()
        tray.click(row["key"], "right")
        assert [lparam & 0xFFFF for _, _, lparam in program.got] == [0x0204, 0x0205, 0x007B]

        program.tell(helper.NIM_MODIFY, helper.NIF_TIP, tip="Ses %70")
        assert wait(app, lambda: tray.model.rows and tray.model.rows[0]["tip"] == "Ses %70")
        program.tell(helper.NIM_DELETE, 0)
        assert wait(app, lambda: not tray.model.rows)
    finally:
        program.close()
        tray.stop()
    assert wait(app, lambda: not program.u.FindWindowW(TEST_CLASS, None), 5)  # its input ended: it let go and stopped


def test_only_one_helper_holds_a_tray():
    first = Tray(Store(), tray_class=TEST_CLASS + "2")
    app = QCoreApplication.instance() or QCoreApplication([])
    lines = []
    first.start()
    u = ctypes.WinDLL("user32")
    u.FindWindowW.argtypes, u.FindWindowW.restype = [w.LPCWSTR, w.LPCWSTR], w.HWND
    try:
        assert wait(app, lambda: u.FindWindowW(TEST_CLASS + "2", None))
        second = helper_process(lines.append)
        assert wait(app, lambda: any("stopped" in line for line in lines))
        assert {"error": "another Trayium holds the tray"} in lines
        second.close()
    finally:
        first.stop()


def helper_process(lines):
    from trayium.icons import HelperProcess

    return HelperProcess(lines, None, TEST_CLASS + "2")


def test_an_icon_of_two_colours_is_seen():
    u = ctypes.WinDLL("user32")
    u.CreateIcon.restype, u.CreateIcon.argtypes = w.HICON, [w.HINSTANCE, ctypes.c_int, ctypes.c_int, ctypes.c_byte, ctypes.c_byte, ctypes.c_char_p, ctypes.c_char_p]
    u.DestroyIcon.argtypes = [w.HICON]
    # On every row: 4 dots black, 4 white, 4 turned over, 4 where the screen stays
    icon = u.CreateIcon(None, 16, 16, 1, 1, bytes([0b00000000, 0b11111111] * 16), bytes([0b00001111, 0b11110000] * 16))
    try:
        found = helper.Helper(TEST_CLASS).image(icon)
    finally:
        u.DestroyIcon(icon)
    picture = QImage.fromData(base64.b64decode(found.split(",")[1]))
    assert (picture.width(), picture.height()) == (16, 16)
    assert [picture.pixelColor(x, 8).getRgb() for x in (1, 5, 9)] == [(0, 0, 0, 255), (255, 255, 255, 255), (255, 255, 255, 255)]
    assert picture.pixelColor(13, 8).alpha() == 0


def test_showing_ourselves_does_not_show_explorers_taskbar():
    """A script that hides the first window of the taskbar's class means Explorer's, so that is passed on. Our own appearance is not:
    Gubernium may be hiding the taskbar in the same moment."""
    class Windows:
        done = []  # noqa: RUF012

        def IsWindow(self, _hwnd):
            return True

        def ShowWindowAsync(self, hwnd, how):
            self.done.append((hwnd, how))

    holder = helper.Helper()  # opens nothing yet
    holder.u, holder.taskbar = Windows(), 42
    holder._handle(7, helper.WM_SHOWWINDOW, 0, 0)
    assert Windows.done == [(42, 0)]
    holder._showing = True
    holder._handle(7, helper.WM_SHOWWINDOW, 1, 0)
    assert Windows.done == [(42, 0)]
