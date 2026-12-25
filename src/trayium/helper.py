"""Trayium's helper: holds the notification area for the programs that put icons there.

Programs hand their tray icons to the top-level window of the class "Shell_TrayWnd": Shell_NotifyIcon finds the first one.
The helper opens an invisible window of that class above the Windows taskbar's and reads every message, then passes it on
to the real taskbar unchanged, so the Windows taskbar and its tray keep working as before.

It runs in a process of its own because programs wait for the answer: the process that draws Trayium may be busy.
It does not load Qt, so it stays small. The method is the one YASB uses (see THIRD_PARTY.md); this code is our own.

Talks with Trayium through its standard input and output, a line of JSON each:
    out  {"ready": true, "rival": ""}            started; rival: the program of another such window in front of ours
    out  {"set": {"id": 3, ...}}                 an icon is new or has changed; "image" only when the picture changed
    out  {"drop": 3}                             an icon has gone
    out  {"rival": "C:\\...\\x.exe"}            another program's window has come in front of ours ("" when it has gone)
    out  {"error": "..."}                        could not start
    in   refresh                                 ask the programs to give their icons again
    The end of the input stops the helper.

python -m trayium.helper [--class NAME] [--log FILE]
    --class: a window class of another name, for tests: it does not stand in front, forward or ask programs for icons.
"""

import base64
import ctypes
import json
import logging
import os
import struct
import sys
import threading
import uuid
import zlib
from ctypes import wintypes as w

log = logging.getLogger("trayium.helper")
TRAY_CLASS = "Shell_TrayWnd"

# NOTIFYICONDATA as programs send it: handles arrive as 32 bits on 64-bit Windows as well
NIM_ADD, NIM_MODIFY, NIM_DELETE, NIM_SETVERSION = 0, 1, 2, 4
NIF_MESSAGE, NIF_ICON, NIF_TIP, NIF_STATE, NIF_GUID = 0x01, 0x02, 0x04, 0x08, 0x20
NIS_HIDDEN = 0x01
# Explorer's own icons (battery, volume, network): Explorer draws them itself and they do nothing elsewhere
EXPLORERS_OWN = {"7820ae75-23e3-4229-82c1-e41cb67d5b9c", "7820ae73-23e3-4229-82c1-e41cb67d5b9c", "7820ae74-23e3-4229-82c1-e41cb67d5b9c"}

WM_DESTROY, WM_SHOWWINDOW, WM_CLOSE, WM_ACTIVATEAPP, WM_COPYDATA, WM_COMMAND, WM_TIMER, WM_USER = 0x02, 0x18, 0x10, 0x1C, 0x4A, 0x111, 0x113, 0x400
WM_REFRESH = 0x8001  # WM_APP + 1: asked for through the input
POSTED_TO_TASKBAR = WM_USER + 372  # Explorer expects this one posted, not sent
TICK = 100  # ms: the window stays in front, changes are written out
SWEEP_EVERY = 20  # ticks: icons of windows that are gone are dropped
RIVAL_EVERY = 50  # ticks


class GUID(ctypes.Structure):
    _fields_ = [("a", ctypes.c_uint32), ("b", ctypes.c_uint16), ("c", ctypes.c_uint16), ("d", ctypes.c_ubyte * 8)]

    def text(self) -> str:
        return str(uuid.UUID(bytes_le=bytes(self)))


class IconData(ctypes.Structure):
    _fields_ = [("size", ctypes.c_uint32), ("hwnd", ctypes.c_uint32), ("uid", ctypes.c_uint32), ("flags", ctypes.c_uint32), ("message", ctypes.c_uint32),
                ("hicon", ctypes.c_uint32), ("tip", ctypes.c_uint16 * 128), ("state", ctypes.c_uint32), ("state_mask", ctypes.c_uint32),
                ("info", ctypes.c_uint16 * 256), ("version", ctypes.c_uint32), ("info_title", ctypes.c_uint16 * 64), ("info_flags", ctypes.c_uint32),
                ("guid", GUID), ("balloon_icon", ctypes.c_uint32)]


class TrayData(ctypes.Structure):  # what WM_COPYDATA of type 1 carries
    _fields_ = [("signature", ctypes.c_uint32), ("op", ctypes.c_uint32), ("icon", IconData)]


class CopyData(ctypes.Structure):
    _fields_ = [("kind", ctypes.c_size_t), ("size", w.DWORD), ("data", ctypes.c_void_p)]


def _text(chars) -> str:
    return bytes(chars).decode("utf-16-le", "ignore").split("\0")[0].replace("\r", "")


def parse(raw: bytes) -> tuple[int, dict] | None:
    """The operation and the fields of a tray message (WM_COPYDATA of type 1). Older programs send a shorter structure."""
    if len(raw) < 8 + 24:
        return None
    data = TrayData.from_buffer_copy(raw[: ctypes.sizeof(TrayData)].ljust(ctypes.sizeof(TrayData), b"\0"))
    i = data.icon
    has_guid = i.flags & NIF_GUID and len(raw) >= TrayData.icon.offset + IconData.guid.offset + ctypes.sizeof(GUID)
    return data.op, {"hwnd": i.hwnd, "uid": i.uid, "flags": i.flags, "message": i.message, "hicon": i.hicon, "tip": _text(i.tip),
                     "state": i.state, "state_mask": i.state_mask, "version": i.version, "guid": i.guid.text() if has_guid else ""}


def png(width: int, height: int, bgra: bytes, mask: bytes | None = None) -> bytes:
    """32-bit BGRA rows, top first, to a PNG. Old icons have no alpha: their mask says what is transparent (white)."""
    rgba = bytearray(bgra)
    rgba[0::4], rgba[2::4] = bgra[2::4], bgra[0::4]
    if not any(bgra[3::4]):
        rgba[3::4] = bytes(0 if m else 255 for m in mask[0::4]) if mask else b"\xff" * (width * height)
    rows = b"".join(b"\0" + bytes(rgba[y * width * 4:(y + 1) * width * 4]) for y in range(height))

    def chunk(kind: bytes, body: bytes) -> bytes:
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))

    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(rows, 6)) + chunk(b"IEND", b"")


def two_colours(both: bytes) -> bytes:
    """An icon of one bit a pixel: the upper half says where the screen stays, the lower half what is turned over there. As BGRA."""
    half = len(both) // 2
    keep, turn = both[0:half:4], both[half::4]
    out = bytearray(half)
    out[0::4] = out[1::4] = out[2::4] = bytes(255 if t else 0 for t in turn)  # turned over on a dark bar: light
    out[3::4] = bytes(0 if k and not t else 255 for k, t in zip(keep, turn, strict=True))
    return bytes(out)


class Book:
    """The icons the programs have given. Turns add, modify and delete messages into a list, and the list's changes into lines."""

    def __init__(self) -> None:
        self.icons: dict[int, dict] = {}
        self._next = 1
        self._changed: set[int] = set()
        self._gone: list[int] = []
        self._sent_images: dict[int, str] = {}

    def find(self, guid: str, hwnd: int, uid: int) -> dict | None:
        if guid:
            for icon in self.icons.values():
                if icon["guid"] == guid:
                    return icon
        return next((i for i in self.icons.values() if i["hwnd"] == hwnd and i["uid"] == uid), None)

    def apply(self, op: int, d: dict, image_of, program_of) -> None:
        """image_of(hicon) -> data URL, program_of(hwnd) -> (path, process id); both are called at once, while the handles live."""
        if d["guid"] in EXPLORERS_OWN:
            return
        icon = self.find(d["guid"], d["hwnd"], d["uid"])
        if op == NIM_DELETE:
            if icon:
                self._drop(icon["id"])
            return
        if op not in (NIM_ADD, NIM_MODIFY, NIM_SETVERSION):
            return
        if icon is None:
            if op == NIM_SETVERSION:
                return
            path, pid = program_of(d["hwnd"])
            icon = {"id": self._next, "hwnd": d["hwnd"], "uid": d["uid"], "guid": d["guid"], "exe": path, "pid": pid,
                    "message": 0, "version": 0, "tip": "", "image": "", "hidden": False}
            self._next += 1
            self.icons[icon["id"]] = icon
            log.info("Icon %s from %s", icon["id"], os.path.basename(path) or "?")
        elif d["hwnd"] and d["hwnd"] != icon["hwnd"]:  # the program was started again and gives the same GUID
            icon["hwnd"] = d["hwnd"]
            icon["exe"], icon["pid"] = program_of(d["hwnd"])
        icon["uid"] = d["uid"] or icon["uid"]
        self._changed.add(icon["id"])
        if op == NIM_SETVERSION:
            if 0 < d["version"] <= 4:
                icon["version"] = d["version"]
            return
        if d["flags"] & NIF_MESSAGE:
            icon["message"] = d["message"]
        if d["flags"] & NIF_TIP:
            icon["tip"] = d["tip"]
        if d["flags"] & NIF_STATE and d["state_mask"] & NIS_HIDDEN:
            icon["hidden"] = bool(d["state"] & NIS_HIDDEN)
        if d["flags"] & NIF_ICON and (image := image_of(d["hicon"])):
            icon["image"] = image

    def _drop(self, number: int) -> None:
        log.info("Icon %s gone", number)
        del self.icons[number]
        self._changed.discard(number)
        if self._sent_images.pop(number, None) is not None:
            self._gone.append(number)

    def sweep(self, alive) -> None:
        """Programs that stopped without taking their icon away."""
        for number in [n for n, i in self.icons.items() if not alive(i["hwnd"])]:
            self._drop(number)

    def lines(self) -> list[dict]:
        """What changed since the last call. An icon is first sent once it has a picture."""
        out = [{"drop": n} for n in self._gone]
        self._gone = []
        for number in sorted(self._changed):
            icon = self.icons[number]
            if not icon["image"]:
                continue
            sent = {k: v for k, v in icon.items() if k != "image"}
            if self._sent_images.get(number) != icon["image"]:
                sent["image"] = self._sent_images[number] = icon["image"]
            out.append({"set": sent})
        self._changed = set()
        return out


class Helper:
    def __init__(self, tray_class: str = TRAY_CLASS) -> None:
        self.tray_class = tray_class
        self.trial = tray_class != TRAY_CLASS
        self.book = Book()
        self.hwnd = 0
        self.taskbar = 0  # Explorer's window
        self.rival = ""
        self._showing = False
        self._ticks = 0
        self._write_lock = threading.Lock()
        self.u, self.k, self.g = ctypes.WinDLL("user32", use_last_error=True), ctypes.WinDLL("kernel32", use_last_error=True), ctypes.WinDLL("gdi32")
        u, k, g = self.u, self.k, self.g
        L, P = ctypes.c_ssize_t, ctypes.c_size_t
        self.PROC = ctypes.WINFUNCTYPE(L, w.HWND, w.UINT, P, L)

        class WndClass(ctypes.Structure):
            _fields_ = [("style", w.UINT), ("proc", self.PROC), ("cls_extra", ctypes.c_int), ("wnd_extra", ctypes.c_int), ("instance", w.HINSTANCE),
                        ("icon", w.HICON), ("cursor", w.HANDLE), ("background", w.HBRUSH), ("menu", w.LPCWSTR), ("name", w.LPCWSTR)]

        class IconInfo(ctypes.Structure):
            _fields_ = [("is_icon", w.BOOL), ("x", w.DWORD), ("y", w.DWORD), ("mask", w.HBITMAP), ("color", w.HBITMAP)]

        class Bitmap(ctypes.Structure):
            _fields_ = [("type", ctypes.c_long), ("width", ctypes.c_long), ("height", ctypes.c_long), ("stride", ctypes.c_long),
                        ("planes", w.WORD), ("bits", w.WORD), ("data", ctypes.c_void_p)]

        class Process(ctypes.Structure):  # PROCESSENTRY32W
            _fields_ = [("size", w.DWORD), ("usage", w.DWORD), ("pid", w.DWORD), ("heap", ctypes.c_size_t), ("module", w.DWORD), ("threads", w.DWORD),
                        ("parent", w.DWORD), ("priority", ctypes.c_long), ("flags", w.DWORD), ("name", w.WCHAR * 260)]

        self.WndClass, self.IconInfo, self.Bitmap, self.Process = WndClass, IconInfo, Bitmap, Process
        for dll, name, args, result in (
            (u, "RegisterClassW", [ctypes.POINTER(WndClass)], w.ATOM), (u, "DefWindowProcW", [w.HWND, w.UINT, P, L], L),
            (u, "CreateWindowExW", [w.DWORD, w.LPCWSTR, w.LPCWSTR, w.DWORD] + [ctypes.c_int] * 4 + [w.HWND, w.HMENU, w.HINSTANCE, w.LPVOID], w.HWND),
            (u, "SetWindowPos", [w.HWND, w.HWND] + [ctypes.c_int] * 4 + [w.UINT], w.BOOL), (u, "SetTimer", [w.HWND, P, w.UINT, ctypes.c_void_p], P),
            (u, "SendMessageTimeoutW", [w.HWND, w.UINT, P, L, w.UINT, w.UINT, ctypes.POINTER(P)], L),
            (u, "PostMessageW", [w.HWND, w.UINT, P, L], w.BOOL), (u, "SendNotifyMessageW", [w.HWND, w.UINT, P, L], w.BOOL),
            (u, "RegisterWindowMessageW", [w.LPCWSTR], w.UINT), (u, "FindWindowExW", [w.HWND, w.HWND, w.LPCWSTR, w.LPCWSTR], w.HWND),
            (u, "FindWindowW", [w.LPCWSTR, w.LPCWSTR], w.HWND), (u, "IsWindow", [w.HWND], w.BOOL), (u, "GetWindow", [w.HWND, w.UINT], w.HWND),
            (u, "GetTopWindow", [w.HWND], w.HWND), (u, "GetWindowThreadProcessId", [w.HWND, ctypes.POINTER(w.DWORD)], w.DWORD),
            (u, "SetPropW", [w.HWND, w.LPCWSTR, w.HANDLE], w.BOOL), (u, "DestroyWindow", [w.HWND], w.BOOL), (u, "ShowWindowAsync", [w.HWND, ctypes.c_int], w.BOOL),
            (u, "ShowWindow", [w.HWND, ctypes.c_int], w.BOOL), (u, "IsWindowVisible", [w.HWND], w.BOOL), (u, "GetCursorPos", [ctypes.POINTER(w.POINT)], w.BOOL),
            (u, "GetIconInfo", [w.HICON, ctypes.POINTER(IconInfo)], w.BOOL), (u, "GetDC", [w.HWND], w.HDC), (u, "ReleaseDC", [w.HWND, w.HDC], ctypes.c_int),
            (u, "GetMessageW", [ctypes.POINTER(w.MSG), w.HWND, w.UINT, w.UINT], w.BOOL), (u, "DispatchMessageW", [ctypes.POINTER(w.MSG)], L),
            (u, "PostQuitMessage", [ctypes.c_int], None),
            (k, "GetModuleHandleW", [w.LPCWSTR], w.HMODULE), (k, "OpenProcess", [w.DWORD, w.BOOL, w.DWORD], w.HANDLE), (k, "CloseHandle", [w.HANDLE], w.BOOL),
            (k, "QueryFullProcessImageNameW", [w.HANDLE, w.DWORD, w.LPWSTR, ctypes.POINTER(w.DWORD)], w.BOOL),
            (k, "CreateMutexW", [ctypes.c_void_p, w.BOOL, w.LPCWSTR], w.HANDLE), (k, "CreateToolhelp32Snapshot", [w.DWORD, w.DWORD], w.HANDLE),
            (k, "Process32FirstW", [w.HANDLE, ctypes.POINTER(Process)], w.BOOL), (k, "Process32NextW", [w.HANDLE, ctypes.POINTER(Process)], w.BOOL),
            (g, "GetObjectW", [w.HANDLE, ctypes.c_int, ctypes.c_void_p], ctypes.c_int), (g, "DeleteObject", [w.HANDLE], w.BOOL),
            (g, "GetDIBits", [w.HDC, w.HBITMAP, w.UINT, w.UINT, ctypes.c_void_p, ctypes.c_void_p, w.UINT], ctypes.c_int),
        ):
            f = getattr(dll, name)
            f.argtypes, f.restype = args, result
        self.taskbar_created = u.RegisterWindowMessageW("TaskbarCreated")

    # --- what is known about a window ---
    def pid(self, hwnd: int) -> int:
        pid = w.DWORD()
        self.u.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        return pid.value

    def path(self, pid: int) -> str:
        process = self.k.OpenProcess(0x1000, False, pid) if pid else None  # PROCESS_QUERY_LIMITED_INFORMATION
        if not process:
            return ""
        try:
            text, size = ctypes.create_unicode_buffer(1024), w.DWORD(1024)
            return text.value if self.k.QueryFullProcessImageNameW(process, 0, text, ctypes.byref(size)) else ""
        finally:
            self.k.CloseHandle(process)

    def program(self, hwnd: int) -> tuple[str, int]:
        """The program's path. Of a program that runs as administrator only the file name can be read, from the process list."""
        pid = self.pid(hwnd)
        if found := self.path(pid):
            return found, pid
        snapshot = self.k.CreateToolhelp32Snapshot(2, 0)
        entry = self.Process(size=ctypes.sizeof(self.Process))
        try:
            more = self.k.Process32FirstW(snapshot, ctypes.byref(entry))
            while more:
                if entry.pid == pid:
                    return entry.name, pid
                more = self.k.Process32NextW(snapshot, ctypes.byref(entry))
        finally:
            self.k.CloseHandle(snapshot)
        return "", pid

    def image(self, hicon: int) -> str:
        info = self.IconInfo()
        if not hicon or not self.u.GetIconInfo(hicon, ctypes.byref(info)):
            return ""
        dc = self.u.GetDC(None)
        try:
            bitmap = self.Bitmap()
            drawn = info.color or info.mask  # without a picture in colour the mask holds both
            if not drawn or not self.g.GetObjectW(drawn, ctypes.sizeof(bitmap), ctypes.byref(bitmap)) or not (0 < bitmap.width <= 256 and 0 < bitmap.height <= 512):
                return ""
            width, height = bitmap.width, bitmap.height

            def pixels(handle) -> bytes:
                header = struct.pack("<IiiHHIIiiII", 40, width, -height, 1, 32, 0, 0, 0, 0, 0, 0) + b"\0" * 12  # top row first
                buffer = ctypes.create_string_buffer(width * height * 4)
                return buffer.raw if self.g.GetDIBits(dc, handle, 0, height, buffer, ctypes.create_string_buffer(header), 0) else b""

            color = pixels(drawn)
            if not color or not info.color and not any((color := two_colours(color))[3::4]):
                return ""
            if not info.color:
                return "data:image/png;base64," + base64.b64encode(png(width, height // 2, color)).decode()
            mask = pixels(info.mask) if info.mask and not any(color[3::4]) else None
            return "data:image/png;base64," + base64.b64encode(png(width, height, color, mask)).decode()
        finally:
            self.u.ReleaseDC(None, dc)
            for handle in (info.color, info.mask):
                if handle:
                    self.g.DeleteObject(handle)

    def _find_taskbar(self) -> int:
        found = None
        while found := self.u.FindWindowExW(None, found, TRAY_CLASS, None):
            if found != self.hwnd and os.path.basename(self.path(self.pid(found))).lower() == "explorer.exe":
                return found
        return 0

    def _rival(self) -> str:
        """Another program's window of the same class in front of ours: programs give it their icons, not us."""
        first = self.u.FindWindowW(TRAY_CLASS, None)
        if not first or first == self.hwnd:
            return ""
        path = self.path(self.pid(first))
        return "" if os.path.basename(path).lower() == "explorer.exe" else path or "?"

    # --- the window ---
    def forward(self, hwnd, message, wparam, lparam) -> int:
        if self.trial:
            return self.u.DefWindowProcW(hwnd, message, wparam, lparam)
        if not self.taskbar or not self.u.IsWindow(self.taskbar):
            self.taskbar = self._find_taskbar()
        if not self.taskbar:
            return self.u.DefWindowProcW(hwnd, message, wparam, lparam) if message != WM_COPYDATA else 1
        if message == POSTED_TO_TASKBAR:
            self.u.PostMessageW(self.taskbar, message, wparam, lparam)
            return self.u.DefWindowProcW(hwnd, message, wparam, lparam)
        result = ctypes.c_size_t()
        if not self.u.SendMessageTimeoutW(self.taskbar, message, wparam, lparam, 0x0002, 2000, ctypes.byref(result)):  # SMTO_ABORTIFHUNG
            return 1 if message == WM_COPYDATA else 0
        return ctypes.c_ssize_t(result.value).value

    def _proc(self, hwnd, message, wparam, lparam) -> int:
        try:
            return self._handle(hwnd, message, wparam, lparam)
        except Exception:
            log.exception("Message %#x", message)
            return 0

    def _handle(self, hwnd, message, wparam, lparam) -> int:
        u = self.u
        if message == WM_TIMER:
            self._tick()
            return 0
        if message == WM_CLOSE:
            u.DestroyWindow(hwnd)
            return 0
        if message == WM_DESTROY:
            u.PostQuitMessage(0)
            return 0
        if message == WM_REFRESH:
            self.refresh()
            return 0
        if message == WM_SHOWWINDOW and not lparam:
            # Scripts that hide the taskbar look for a window of this class and show or hide the first one: it is meant for Explorer's.
            # But not when we show ourselves: somebody may have hidden Explorer's in the same moment
            if not self.trial and not self._showing:
                if not self.taskbar or not u.IsWindow(self.taskbar):
                    self.taskbar = self._find_taskbar()
                if self.taskbar:
                    u.ShowWindowAsync(self.taskbar, 5 if wparam else 0)
            return 0
        if message == self.taskbar_created:
            u.SetPropW(hwnd, "TaskbandHWND", hwnd)
            return 0
        if message == WM_COPYDATA:
            copy = ctypes.cast(lparam, ctypes.POINTER(CopyData)).contents
            if copy.size and copy.data:
                if copy.kind == 1:  # an icon is added, changed or taken away
                    parsed = parse(ctypes.string_at(copy.data, min(copy.size, ctypes.sizeof(TrayData))))
                    if parsed:
                        self.book.apply(*parsed, self.image, self.program)
                elif copy.kind == 3 and copy.size >= 8:  # a program asks where its icon is: where the pointer is, in our window
                    which = ctypes.cast(copy.data, ctypes.POINTER(ctypes.c_uint32))[1]
                    point = w.POINT()
                    u.GetCursorPos(ctypes.byref(point))
                    x, y = (point.x, point.y + 1) if which == 1 else (point.x + 1, point.y - 1) if which == 2 else (0, 0)
                    return ctypes.c_int32((x & 0xFFFF) | ((y & 0xFFFF) << 16)).value
            return self.forward(hwnd, message, wparam, lparam)
        if message in (WM_ACTIVATEAPP, WM_COMMAND) or message >= WM_USER:
            return self.forward(hwnd, message, wparam, lparam)
        return u.DefWindowProcW(hwnd, message, wparam, lparam)

    def _tick(self) -> None:
        self._ticks += 1
        if not self.trial:  # in front of Explorer's window, so programs find ours first
            self.u.SetWindowPos(self.hwnd, -1, 0, 0, 0, 0, 0x0013)  # HWND_TOPMOST; no size, no move, no activation
        if self._ticks % SWEEP_EVERY == 0:
            self.book.sweep(self.u.IsWindow)
        if not self.trial and self._ticks % RIVAL_EVERY == 0 and (rival := self._rival()) != self.rival:
            self.rival = rival
            log.warning("Another tray in front of ours: %s", rival) if rival else log.info("The other tray has gone")
            self.write({"rival": rival})
        for line in self.book.lines():
            self.write(line)

    def write(self, line: dict) -> None:
        try:
            with self._write_lock:
                sys.stdout.write(json.dumps(line, ensure_ascii=False) + "\n")
                sys.stdout.flush()
        except (OSError, ValueError):  # Trayium has gone
            self.u.PostMessageW(self.hwnd, WM_CLOSE, 0, 0)

    def refresh(self) -> None:
        """Asks every program to give its icons again, as when Explorer starts."""
        if self.trial:
            return
        own, hwnd, count = os.getpid(), self.u.GetTopWindow(None), 0
        while hwnd and count < 5000:
            count += 1
            if self.pid(hwnd) != own:
                self.u.SendNotifyMessageW(hwnd, self.taskbar_created, 0, 0)
            hwnd = self.u.GetWindow(hwnd, 2)  # GW_HWNDNEXT

    def _listen(self) -> None:
        for line in sys.stdin:
            if line.strip() == "refresh":
                self.u.PostMessageW(self.hwnd, WM_REFRESH, 0, 0)
        self.u.PostMessageW(self.hwnd, WM_CLOSE, 0, 0)

    def run(self) -> int:
        u, k = self.u, self.k
        k.CreateMutexW(None, False, "Local\\ium-trayium-" + self.tray_class)
        if ctypes.get_last_error() == 183:  # ERROR_ALREADY_EXISTS
            self.write({"error": "another Trayium holds the tray"})
            return 1
        instance = k.GetModuleHandleW(None)
        self._keep = self.PROC(self._proc)
        if not u.RegisterClassW(ctypes.byref(self.WndClass(proc=self._keep, instance=instance, name=self.tray_class))):
            self.write({"error": f"window class: {ctypes.get_last_error()}"})
            return 1
        self.hwnd = u.CreateWindowExW(0x80 if self.trial else 0x88, self.tray_class, self.tray_class, 0x86000000, 0, 0, 0, 0, None, None, instance, None)
        if not self.hwnd:
            self.write({"error": f"window: {ctypes.get_last_error()}"})
            return 1
        if not self.trial:
            u.SetWindowPos(self.hwnd, -1, 0, 0, 0, 0, 0x0013)
            self.taskbar = self._find_taskbar()
            if self.taskbar and u.IsWindowVisible(self.taskbar):
                self._showing = True
                u.ShowWindow(self.hwnd, 8)  # SW_SHOWNA, no size: only so that it is "visible" like Explorer's, some programs ask
                self._showing = False
            self.rival = self._rival()
        u.SetTimer(self.hwnd, 1, TICK, None)
        threading.Thread(target=self._listen, daemon=True, name="input").start()
        self.write({"ready": True, "rival": self.rival})
        if not self.trial:
            threading.Timer(0.4, lambda: u.PostMessageW(self.hwnd, WM_REFRESH, 0, 0)).start()
        log.info("Holding the tray%s", f" (trial class {self.tray_class})" if self.trial else "")
        message = w.MSG()
        while u.GetMessageW(ctypes.byref(message), None, 0, 0) > 0:
            u.DispatchMessageW(ctypes.byref(message))
        log.info("Let the tray go")
        return 0


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)

    def option(name: str, default: str) -> str:
        return args[args.index(name) + 1] if name in args and args.index(name) + 1 < len(args) else default

    if log_file := option("--log", ""):
        from logging.handlers import RotatingFileHandler

        logging.basicConfig(level=logging.INFO, handlers=[RotatingFileHandler(log_file, maxBytes=100_000, backupCount=1, encoding="utf-8")],
                            format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stdin.reconfigure(encoding="utf-8")
    try:
        ctypes.WinDLL("user32").SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))  # per monitor: the pointer in real pixels
        return Helper(option("--class", TRAY_CLASS)).run()
    except Exception as error:
        log.exception("The helper stopped")
        print(json.dumps({"error": str(error)}), flush=True)
        return 1


if __name__ == "__main__":
    sys.exit(main())
