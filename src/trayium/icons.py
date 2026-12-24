"""The tray icons for the interface: kept up to date from the helper, clicked and closed for the user.

The helper (helper.py) runs in a process of its own; a thread here reads its lines and hands them to the main thread.
In QML: `tray.icons` (a list model), `tray.order`, `tray.rival`, and the slots below.
"""

import ctypes
import json
import logging
import os
import subprocess
import sys
import threading
import time
from functools import lru_cache
from pathlib import Path

from iumkit.launch import helper_command
from PySide6.QtCore import Property, QAbstractListModel, QBuffer, QByteArray, QModelIndex, QObject, Qt, QTimer, Signal, Slot
from PySide6.QtGui import QImage

log = logging.getLogger("trayium")
WINDOWS = sys.platform == "win32"
HELPER = Path(__file__).with_name("helper.py")
NOT_CLOSED = {"explorer.exe", "securityhealthsystray.exe"}  # parts of Windows
SHARED_HOSTS = {"svchost.exe", "services.exe", "lsass.exe", "wininit.exe", "explorer.exe"}  # stopping one would stop other services
ORDER_KEEP = 200
RESTART_AFTER = 5.0  # s between tries to start a helper that stopped


class HelperProcess:
    """The helper as a process. `lines` is called with every line it writes, on the reading thread."""

    def __init__(self, lines, log_file: Path | None = None, tray_class: str = "") -> None:
        command = helper_command(HELPER)
        if log_file:
            command += ["--log", str(log_file)]
        if tray_class:
            command += ["--class", tray_class]
        self._process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
                                         encoding="utf-8", creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        self._lines = lines
        self._thread = threading.Thread(target=self._read, daemon=True, name="tray helper")
        self._thread.start()

    def _read(self) -> None:
        for line in self._process.stdout:
            try:
                self._lines(json.loads(line))
            except ValueError:
                log.warning("Not understood from the helper: %r", line[:200])
        self._lines({"stopped": self._process.wait()})

    def ask(self, command: str) -> None:
        try:
            self._process.stdin.write(command + "\n")
            self._process.stdin.flush()
        except (OSError, ValueError):
            pass

    def close(self) -> None:
        try:
            self._process.stdin.close()  # its input ends: it lets the tray go and stops
        except OSError:
            pass
        try:
            self._process.wait(3)
        except subprocess.TimeoutExpired:
            self._process.kill()
        self._thread.join(2)  # its last word is said while there is still somebody to hear it


_NAMES: dict[str, str] = {}


def program_name(path: str) -> str:
    """The program's description ("Steam"), or its file name."""
    if path not in _NAMES:
        name = ""
        if WINDOWS and path:
            try:
                v = ctypes.WinDLL("version")
                size = v.GetFileVersionInfoSizeW(path, None)
                data = ctypes.create_string_buffer(size or 1)
                pointer, length = ctypes.c_void_p(), ctypes.c_uint()
                if size and v.GetFileVersionInfoW(path, 0, size, data) and v.VerQueryValueW(data, "\\VarFileInfo\\Translation", ctypes.byref(pointer), ctypes.byref(length)) and length.value >= 4:
                    language, page = ctypes.cast(pointer, ctypes.POINTER(ctypes.c_uint16))[0:2]
                    if v.VerQueryValueW(data, f"\\StringFileInfo\\{language:04x}{page:04x}\\FileDescription", ctypes.byref(pointer), ctypes.byref(length)) and length.value:
                        name = ctypes.wstring_at(pointer, length.value).split("\0")[0].strip()
            except OSError:
                pass
        if not name:
            base = path.replace("\\", "/").rsplit("/", 1)[-1]
            name = base[:-4] if base.lower().endswith(".exe") else base
            name = name[:1].upper() + name[1:] if name else "?"
        _NAMES[path] = name
    return _NAMES[path]


def file_name(path: str) -> str:
    return path.replace("\\", "/").rsplit("/", 1)[-1].lower()


def service_of(pid: int, processes: dict, services: dict) -> str:
    """Was the process started by a Windows service? processes: {pid: (parent pid, file name)}, services: {pid: [service names]}.

    Shared hosts such as svchost do not count: they hold other services too, stopping one would harm the system.
    """
    for _ in range(3):
        if pid not in processes:
            return ""
        parent, name = processes[pid]
        if name.lower() in SHARED_HOSTS:
            return ""
        if len(services.get(pid, [])) == 1 and '"' not in services[pid][0]:
            return services[pid][0]
        pid = parent
    return ""


COLOURED = 24  # how far apart red, green and blue are before a dot counts as coloured


@lru_cache(maxsize=128)
def seen_on_both(image: str) -> tuple[str, str]:
    """Windows' own icons and many others are plain white, for a dark taskbar, or plain black, for a light one: on the other ground
    nobody sees them. Told for such an icon: "white" or "black", and the same picture turned round, only a coloured mark on it (a red
    dot, a green tick) stays as it is. Any other: ("", "")."""
    picture = QImage.fromData(QByteArray.fromBase64(image.partition(",")[2].encode())).convertToFormat(QImage.Format.Format_RGBA8888)
    if picture.isNull():
        return "", ""
    wide, tall = picture.width(), picture.height()
    data = bytearray(picture.constBits())  # four bytes a dot, so no row is padded
    dots = {i // 4: data[i : i + 3] for i in range(0, len(data), 4) if data[i + 3] > 40}
    plain = {i for i, d in dots.items() if max(d) - min(d) <= COLOURED}
    if len(plain) < len(dots) * 0.65 or not plain:
        return "", ""
    # Its rim decides whether it is seen, not what lies inside
    rim = [i for i in dots if i % wide in (0, wide - 1) or i // wide in (0, tall - 1) or not {i - 1, i + 1, i - wide, i + wide} <= dots.keys()]
    if sum(i in plain for i in rim) < len(rim) * 0.6:
        return "", ""
    tone = "white" if sum(min(dots[i]) < 110 for i in plain) <= len(plain) * 0.12 else "black" if sum(max(dots[i]) > 110 for i in plain) <= len(plain) * 0.12 else ""
    if not tone:
        return "", ""
    for i in range(0, len(data), 4):
        r, g, b = data[i : i + 3]
        turned = max(0.0, min(1.0, 1 - (max(r, g, b) - min(r, g, b) - COLOURED) / 100))  # softly, where a mark's edge mixes with the white
        data[i : i + 3] = bytes(round(v + (255 - 2 * v) * turned) for v in (r, g, b))
    room = QBuffer()
    room.open(QBuffer.OpenModeFlag.WriteOnly)
    QImage(bytes(data), wide, tall, wide * 4, QImage.Format.Format_RGBA8888).save(room, "PNG")
    return tone, "data:image/png;base64," + bytes(room.data().toBase64()).decode()


class Icons(QAbstractListModel):
    """The icons in the order they came. Where each is shown is in `order` (keys), so moving one does not rebuild the list."""

    ROLES = ("key", "name", "tip", "image", "closable", "tone", "turned")

    def __init__(self) -> None:
        super().__init__()
        self.rows: list[dict] = []

    def roleNames(self):
        return {Qt.ItemDataRole.UserRole + i: QByteArray(role.encode()) for i, role in enumerate(self.ROLES)}

    def rowCount(self, parent=QModelIndex()):  # noqa: B008
        return 0 if parent.isValid() else len(self.rows)

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or not 0 <= index.row() < len(self.rows):
            return None
        number = role - Qt.ItemDataRole.UserRole
        return self.rows[index.row()][self.ROLES[number]] if 0 <= number < len(self.ROLES) else None

    def apply(self, rows: list[dict]) -> None:
        """Rows that stay are changed in place, so their pictures are not loaded again."""
        wanted = {r["key"] for r in rows}
        for i in reversed(range(len(self.rows))):
            if self.rows[i]["key"] not in wanted:
                self.beginRemoveRows(QModelIndex(), i, i)
                del self.rows[i]
                self.endRemoveRows()
        where = {r["key"]: i for i, r in enumerate(self.rows)}
        for row in rows:
            if row["key"] in where:
                i = where[row["key"]]
                if self.rows[i] != row:
                    self.rows[i] = row
                    self.dataChanged.emit(self.index(i), self.index(i))
            else:
                self.beginInsertRows(QModelIndex(), len(self.rows), len(self.rows))
                self.rows.append(row)
                self.endInsertRows()



class Tray(QObject):
    orderChanged = Signal()
    rivalChanged = Signal()
    notClosed = Signal(str)  # the program's name
    _line = Signal(dict)

    def __init__(self, settings, log_file: Path | None = None, start=HelperProcess, tray_class: str = "") -> None:
        super().__init__()
        self.settings = settings
        self.model = Icons()
        self._raw: dict[int, dict] = {}  # what the helper said, by its number
        self._by_key: dict[str, dict] = {}
        self._order: list[str] = []
        self._rival = ""
        self._log_file, self._start, self._class = log_file, start, tray_class
        self._helper = None
        self._started = 0.0
        self._quit = False
        self.events: list = []  # what was clicked and closed, for tests
        self._line.connect(self._take, Qt.ConnectionType.QueuedConnection)
        self._again = QTimer(self, singleShot=True, interval=round(RESTART_AFTER * 1000))
        self._again.timeout.connect(self.start)

    # --- the helper ---
    def start(self) -> None:
        if self._helper is not None or self._quit:
            return
        self._started = time.monotonic()
        try:
            self._helper = self._start(self._line.emit, self._log_file, self._class)
        except OSError:
            log.exception("The tray helper could not be started")
            self._again.start()

    def stop(self) -> None:
        self._quit = True
        self._again.stop()
        if self._helper is not None:
            helper, self._helper = self._helper, None
            helper.close()

    @Slot()
    def refresh(self) -> None:
        if self._helper is not None:
            self._helper.ask("refresh")

    @Slot(dict)
    def _take(self, line: dict) -> None:
        if "set" in line:
            icon = line["set"]
            known = self._raw.get(icon["id"], {})
            self._raw[icon["id"]] = {**known, **icon}
            self._rebuild()
        elif "drop" in line:
            if self._raw.pop(line["drop"], None) is not None:
                self._rebuild()
        elif "rival" in line:
            if line["rival"] != self._rival:
                self._rival = line["rival"]
                self.rivalChanged.emit()
        elif "error" in line:
            log.error("Tray helper: %s", line["error"])
        elif "stopped" in line:
            self._helper = None
            self._raw = {}
            self._rebuild()
            if not self._quit:
                log.warning("The tray helper stopped (%s); starting it again", line["stopped"])
                self._again.start()

    def _rebuild(self) -> None:
        rows, by_key, seen = [], {}, {}
        own = os.getpid()
        for icon in sorted(self._raw.values(), key=lambda i: i["id"]):
            if icon.get("hidden") or not icon.get("image"):
                continue
            root = icon["guid"] or icon["exe"].lower() or str(icon["hwnd"])
            seen[root] = seen.get(root, 0) + 1
            key = f"{root}#{seen[root]}"
            by_key[key] = icon
            name = program_name(icon["exe"])
            tone, turned = seen_on_both(icon["image"])
            rows.append({"key": key, "tone": tone, "turned": turned, "name": name, "tip": icon["tip"].strip() or name, "image": icon["image"],
                         "closable": file_name(icon["exe"]) not in NOT_CLOSED and icon.get("pid") != own})
        self._by_key = by_key
        self.model.apply(rows)
        saved = {k: i for i, k in enumerate(self.settings.get("order"))}
        order = sorted(by_key, key=lambda k: saved.get(k, ORDER_KEEP + list(by_key).index(k)))
        if order != self._order:
            self._order = order
            self.orderChanged.emit()

    # --- for the interface ---
    @Property(QObject, constant=True)
    def icons(self):
        return self.model

    @Property(list, notify=orderChanged)
    def order(self):
        return self._order

    @Property(str, notify=rivalChanged)
    def rival(self):
        return program_name(self._rival) if self._rival else ""

    @Slot("QVariantList")
    def setOrder(self, order: list) -> None:
        order = [str(k) for k in order if k in self._by_key]
        # The places of programs that are not running now are kept too
        saved = (order + [k for k in self.settings.get("order") if k not in order])[:ORDER_KEEP]
        self.settings.set("order", saved)
        if order != self._order:
            self._order = order
            self.orderChanged.emit()

    @Slot(str, str)
    def click(self, key: str, how: str) -> None:
        """how: left, right or double. Sent as Explorer sends it to the program's tray window."""
        icon = self._by_key.get(key)
        if not icon or not icon.get("message"):
            return
        self.events.append((how, key))
        if not WINDOWS:
            return
        from ctypes import wintypes as w

        u = ctypes.WinDLL("user32")
        u.IsWindow.argtypes = [w.HWND]
        u.SendNotifyMessageW.argtypes = [w.HWND, w.UINT, ctypes.c_size_t, ctypes.c_ssize_t]
        u.AllowSetForegroundWindow.argtypes = [w.DWORD]
        if not u.IsWindow(icon["hwnd"]):
            return
        u.AllowSetForegroundWindow(icon.get("pid", 0))  # its window or menu may come to the front
        point = w.POINT()
        u.GetCursorPos(ctypes.byref(point))

        def pair(low: int, high: int) -> int:
            return ctypes.c_int32((low & 0xFFFF) | ((high & 0xFFFF) << 16)).value

        messages = {"left": [0x0201, 0x0202], "right": [0x0204, 0x0205], "double": [0x0203]}[how]  # button down, up; double click
        if icon["version"] >= 3:
            messages += {"left": [0x0400], "right": [0x007B], "double": []}[how]  # NIN_SELECT, WM_CONTEXTMENU
        for message in messages:
            if icon["version"] > 3:  # NOTIFYICON_VERSION_4: where in wParam, what and which icon in lParam
                wparam, lparam = pair(point.x, point.y) & 0xFFFFFFFF, pair(message, icon["uid"])
            else:
                wparam, lparam = icon["uid"], message
            u.SendNotifyMessageW(icon["hwnd"], icon["message"], wparam, lparam)

    def _way(self, icon: dict) -> tuple[str, str, int]:
        """How it is closed: ("normal" | "admin" | "service", service name, process id)."""
        pid = icon.get("pid", 0)
        if not WINDOWS or not pid:
            return "normal", "", pid
        from ctypes import wintypes as w

        k = ctypes.WinDLL("kernel32")
        k.OpenProcess.argtypes, k.OpenProcess.restype = [w.DWORD, w.BOOL, w.DWORD], w.HANDLE
        k.CloseHandle.argtypes = [w.HANDLE]
        process = k.OpenProcess(0x00100001, False, pid)  # SYNCHRONIZE | PROCESS_TERMINATE
        if process:
            k.CloseHandle(process)
            return "normal", "", pid
        service = service_of(pid, _processes(), _services())
        return ("service", service, pid) if service else ("admin", "", pid)

    @Slot(str, result=str)
    def way(self, key: str) -> str:
        icon = self._by_key.get(key)
        try:
            return self._way(icon)[0] if icon else "normal"
        except Exception:
            log.exception("How it is closed could not be found")
            return "normal"

    @Slot(str)
    def close(self, key: str) -> None:
        """Asks its windows to close first; after two seconds the process is ended.
        A program running as administrator and a service need Windows' own permission window."""
        icon = self._by_key.get(key)
        row = next((r for r in self.model.rows if r["key"] == key), None)
        if not icon or not row or not row["closable"]:
            return
        self.events.append(("close", key))
        if WINDOWS:
            threading.Thread(target=self._close, args=(icon, row["name"]), daemon=True, name="closing").start()

    def _close(self, icon: dict, name: str) -> None:
        from ctypes import wintypes as w

        u = ctypes.WinDLL("user32")
        u.IsWindow.argtypes = [w.HWND]
        try:
            way, service, pid = self._way(icon)
            if not pid:
                return
            if way == "normal":
                _end(pid)
            else:
                program, arguments = ("sc.exe", f'stop "{service}"') if way == "service" else ("taskkill.exe", f"/F /PID {pid}")
                run_as = ctypes.WinDLL("shell32").ShellExecuteW
                run_as.argtypes, run_as.restype = [w.HWND, w.LPCWSTR, w.LPCWSTR, w.LPCWSTR, w.LPCWSTR, ctypes.c_int], ctypes.c_ssize_t
                if run_as(None, "runas", program, arguments, None, 0) <= 32:
                    log.info("%s: permission was not given", name)
                    return
                log.info("Closing %s: %s %s", name, program, arguments)
            for _ in range(24):  # a service can take a few seconds to stop
                if not u.IsWindow(icon["hwnd"]):
                    return
                time.sleep(0.25)
            log.warning("%s did not close (%s)", name, way)
            self.notClosed.emit(name)
        except Exception:
            log.exception("%s could not be closed", name)
            self.notClosed.emit(name)


def _end(pid: int) -> None:
    from ctypes import wintypes as w

    k = ctypes.WinDLL("kernel32")
    k.OpenProcess.argtypes, k.OpenProcess.restype = [w.DWORD, w.BOOL, w.DWORD], w.HANDLE
    k.WaitForSingleObject.argtypes = [w.HANDLE, w.DWORD]
    k.TerminateProcess.argtypes = [w.HANDLE, w.UINT]
    k.CloseHandle.argtypes = [w.HANDLE]
    process = k.OpenProcess(0x00100001, False, pid)
    if not process:
        return
    try:
        subprocess.run(["taskkill", "/PID", str(pid)], creationflags=0x08000000, capture_output=True, timeout=5, check=False)  # asks its windows to close
        if k.WaitForSingleObject(process, 2000):
            k.TerminateProcess(process, 0)
            k.WaitForSingleObject(process, 1000)
    finally:
        k.CloseHandle(process)


def _processes() -> dict:
    from ctypes import wintypes as w

    class Process(ctypes.Structure):
        _fields_ = [("size", w.DWORD), ("usage", w.DWORD), ("pid", w.DWORD), ("heap", ctypes.c_size_t), ("module", w.DWORD), ("threads", w.DWORD),
                    ("parent", w.DWORD), ("priority", ctypes.c_long), ("flags", w.DWORD), ("name", w.WCHAR * 260)]

    k = ctypes.WinDLL("kernel32")
    k.CreateToolhelp32Snapshot.restype = w.HANDLE
    k.Process32FirstW.argtypes = k.Process32NextW.argtypes = [w.HANDLE, ctypes.POINTER(Process)]
    k.CloseHandle.argtypes = [w.HANDLE]
    snapshot = k.CreateToolhelp32Snapshot(2, 0)
    entry, found = Process(size=ctypes.sizeof(Process)), {}
    more = k.Process32FirstW(snapshot, ctypes.byref(entry))
    while more:
        found[entry.pid] = (entry.parent, entry.name)
        more = k.Process32NextW(snapshot, ctypes.byref(entry))
    k.CloseHandle(snapshot)
    return found


def _services() -> dict:
    from ctypes import wintypes as w

    class Service(ctypes.Structure):  # ENUM_SERVICE_STATUS_PROCESSW
        _fields_ = [("name", w.LPWSTR), ("display", w.LPWSTR), ("status", w.DWORD * 7), ("pid", w.DWORD), ("flags", w.DWORD)]

    a = ctypes.WinDLL("advapi32")
    a.OpenSCManagerW.argtypes, a.OpenSCManagerW.restype = [w.LPCWSTR, w.LPCWSTR, w.DWORD], w.HANDLE
    a.CloseServiceHandle.argtypes = [w.HANDLE]
    a.EnumServicesStatusExW.argtypes = [w.HANDLE, ctypes.c_int, w.DWORD, w.DWORD, ctypes.c_void_p, w.DWORD] + [ctypes.POINTER(w.DWORD)] * 3 + [w.LPCWSTR]
    manager = a.OpenSCManagerW(None, None, 4)  # SC_MANAGER_ENUMERATE_SERVICE
    if not manager:
        return {}
    try:
        needed, count, resume = w.DWORD(), w.DWORD(), w.DWORD()
        a.EnumServicesStatusExW(manager, 0, 0x30, 1, None, 0, ctypes.byref(needed), ctypes.byref(count), ctypes.byref(resume), None)  # Win32 services, active
        buffer = ctypes.create_string_buffer(needed.value + 8192)
        resume.value = 0
        if not a.EnumServicesStatusExW(manager, 0, 0x30, 1, buffer, len(buffer), ctypes.byref(needed), ctypes.byref(count), ctypes.byref(resume), None):
            return {}
        found: dict = {}
        for service in (Service * count.value).from_buffer(buffer):
            found.setdefault(service.pid, []).append(service.name)
        return found
    finally:
        a.CloseServiceHandle(manager)
