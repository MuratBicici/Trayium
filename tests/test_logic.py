"""Trayium without the screen: the icon book, the list for the interface, and where the window goes."""

import ctypes
import json
from pathlib import Path

import pytest
from iumkit.manifest import Manifest
from PySide6.QtCore import QCoreApplication, QRect
from PySide6.QtGui import QImage

from trayium import helper
from trayium.helper import NIF_GUID, NIF_ICON, NIF_MESSAGE, NIF_STATE, NIF_TIP, NIM_ADD, NIM_DELETE, NIM_MODIFY, NIM_SETVERSION, Book, png
from trayium.icons import Tray, service_of
from trayium.main import HERE, place

app = QCoreApplication.instance() or QCoreApplication([])


def message(hwnd=100, uid=1, flags=0, tip="", hicon=0, guid="", state=0, state_mask=0, version=0, callback=0x8000):
    return {"hwnd": hwnd, "uid": uid, "flags": flags | (NIF_GUID if guid else 0), "message": callback, "hicon": hicon, "tip": tip,
            "state": state, "state_mask": state_mask, "version": version, "guid": guid}


def images(hicon):
    return f"data:image/png;base64,{hicon}" if hicon else ""


def programs(hwnd):
    return f"C:/Apps/App{hwnd}.exe", hwnd + 1000


def apply(book, op, **fields):
    book.apply(op, message(**fields), images, programs)


def test_an_icon_is_sent_once_it_has_a_picture_and_then_only_what_changed():
    book = Book()
    apply(book, NIM_ADD, flags=NIF_MESSAGE | NIF_TIP, tip="Waiting")
    assert book.lines() == []  # no picture yet
    apply(book, NIM_MODIFY, flags=NIF_ICON, hicon=7)
    [first] = book.lines()
    assert first["set"]["image"].endswith(",7") and first["set"]["tip"] == "Waiting" and first["set"]["exe"] == "C:/Apps/App100.exe"
    assert first["set"]["pid"] == 1100 and first["set"]["message"] == 0x8000
    apply(book, NIM_MODIFY, flags=NIF_TIP, tip="Done")
    [second] = book.lines()
    assert "image" not in second["set"] and second["set"]["tip"] == "Done"
    apply(book, NIM_MODIFY, flags=NIF_ICON, hicon=8)
    assert book.lines()[0]["set"]["image"].endswith(",8")
    apply(book, NIM_SETVERSION, version=4)
    assert book.lines()[0]["set"]["version"] == 4
    apply(book, NIM_DELETE)
    assert book.lines() == [{"drop": first["set"]["id"]}]
    assert book.icons == {}


def test_an_icon_that_was_never_sent_goes_quietly():
    book = Book()
    apply(book, NIM_ADD, flags=NIF_TIP, tip="No picture")
    apply(book, NIM_DELETE)
    assert book.lines() == [] and book.icons == {}


def test_a_program_started_again_keeps_its_icon_by_guid():
    book = Book()
    guid = "11111111-2222-3333-4444-555555555555"
    apply(book, NIM_ADD, hwnd=100, flags=NIF_ICON, hicon=1, guid=guid)
    number = book.lines()[0]["set"]["id"]
    apply(book, NIM_ADD, hwnd=200, flags=NIF_ICON, hicon=1, guid=guid)
    [line] = book.lines()
    assert line["set"]["id"] == number and line["set"]["hwnd"] == 200 and line["set"]["exe"] == "C:/Apps/App200.exe"
    assert len(book.icons) == 1


def test_hidden_icons_and_explorers_own_are_kept_apart():
    book = Book()
    apply(book, NIM_ADD, flags=NIF_ICON | NIF_STATE, hicon=1, state=1, state_mask=1)
    assert book.lines()[0]["set"]["hidden"] is True
    apply(book, NIM_ADD, hwnd=300, flags=NIF_ICON, hicon=1, guid=next(iter(helper.EXPLORERS_OWN)))
    assert book.lines() == [] and len(book.icons) == 1


def test_icons_of_programs_that_stopped_are_swept():
    book = Book()
    apply(book, NIM_ADD, hwnd=100, flags=NIF_ICON, hicon=1)
    apply(book, NIM_ADD, hwnd=200, flags=NIF_ICON, hicon=1)
    ids = {line["set"]["hwnd"]: line["set"]["id"] for line in book.lines()}
    book.sweep(lambda hwnd: hwnd == 200)
    assert book.lines() == [{"drop": ids[100]}]


def test_a_tray_message_is_read_as_programs_send_it():
    data = helper.TrayData(signature=0x34753423, op=NIM_MODIFY)
    data.icon.hwnd, data.icon.uid, data.icon.flags, data.icon.message, data.icon.hicon = 0x1234, 7, NIF_TIP | NIF_GUID | NIF_MESSAGE, 0x8001, 0x99
    for i, char in enumerate("Ses %50"):
        data.icon.tip[i] = ord(char)
    data.icon.guid = helper.GUID.from_buffer_copy(bytes(range(16)))
    op, fields = helper.parse(bytes(data))
    assert (op, fields["hwnd"], fields["uid"], fields["message"], fields["hicon"], fields["tip"]) == (NIM_MODIFY, 0x1234, 7, 0x8001, 0x99, "Ses %50")
    assert fields["guid"] == "03020100-0504-0706-0809-0a0b0c0d0e0f"
    assert helper.parse(bytes(data)[:20]) is None
    short = helper.parse(bytes(data)[:500])  # an older, shorter structure
    assert short[1]["tip"] == "Ses %50" and short[1]["guid"] == ""


def test_pictures_keep_their_transparency():
    # 2x1: a see-through red pixel and a solid blue one, as Windows gives them (BGRA)
    picture = QImage.fromData(png(2, 1, bytes([0, 0, 255, 128, 255, 0, 0, 255])))
    assert picture.pixelColor(0, 0).alpha() == 128 and picture.pixelColor(0, 0).red() > 200
    assert picture.pixelColor(1, 0).blue() == 255 and picture.pixelColor(1, 0).alpha() == 255
    # No alpha at all (an old icon): the mask decides, white is transparent
    old = QImage.fromData(png(2, 1, bytes([0, 0, 255, 0, 255, 0, 0, 0]), bytes([255, 255, 255, 0, 0, 0, 0, 0])))
    assert old.pixelColor(0, 0).alpha() == 0 and old.pixelColor(1, 0).alpha() == 255


class Store:
    def __init__(self, order=()):
        self.values = {"order": list(order)}

    def get(self, key):
        return self.values[key]

    def set(self, key, value):
        self.values[key] = value


class FakeHelper:
    def __init__(self, lines, log_file, tray_class):
        self.lines, self.asked, self.closed = lines, [], False

    def ask(self, command):
        self.asked.append(command)

    def close(self):
        self.closed = True


def started(order=()):
    made = []
    tray = Tray(Store(order), start=lambda *a: made.append(FakeHelper(*a)) or made[-1])
    tray.start()
    return tray, made


def icon(number, exe, guid="", tip="", hidden=False, pid=50):
    return {"set": {"id": number, "hwnd": number * 10, "uid": 1, "guid": guid, "exe": exe, "pid": pid, "message": 0x8000, "version": 4,
                    "tip": tip, "hidden": hidden, "image": f"data:image/png;base64,{number}"}}


def test_the_list_follows_the_helper_and_keeps_the_saved_order():
    tray, _ = started(order=["c:/apps/b.exe#1"])
    for line in (icon(1, "C:/Apps/A.exe", tip="  "), icon(2, "C:/Apps/B.exe", tip="Bee"), icon(3, "C:/Apps/A.exe"), icon(4, "C:/Apps/H.exe", hidden=True)):
        tray._take(line)
    rows = tray.model.rows
    assert [r["key"] for r in rows] == ["c:/apps/a.exe#1", "c:/apps/b.exe#1", "c:/apps/a.exe#2"]
    assert rows[0]["tip"] == "A" and rows[1]["tip"] == "Bee"  # an empty tip shows the program's name
    assert tray.order == ["c:/apps/b.exe#1", "c:/apps/a.exe#1", "c:/apps/a.exe#2"]
    first = rows[1]
    tray._take({"set": {"id": 2, "tip": "Bee 2"}})  # a change: the same row, in place
    assert tray.model.rows[1]["tip"] == "Bee 2" and tray.model.rows[1]["image"] == first["image"]
    tray._take({"drop": 1})
    assert sorted(r["key"] for r in tray.model.rows) == ["c:/apps/a.exe#1", "c:/apps/b.exe#1"]  # the second A is now the first
    assert tray.order == ["c:/apps/b.exe#1", "c:/apps/a.exe#1"]


def test_moved_icons_keep_their_place_also_when_the_program_is_not_running():
    tray, _ = started(order=["c:/apps/gone.exe#1"])
    tray._take(icon(1, "C:/Apps/A.exe"))
    tray._take(icon(2, "C:/Apps/B.exe"))
    tray.setOrder(["c:/apps/b.exe#1", "c:/apps/a.exe#1", "not there"])
    assert tray.order == ["c:/apps/b.exe#1", "c:/apps/a.exe#1"]
    assert tray.settings.get("order") == ["c:/apps/b.exe#1", "c:/apps/a.exe#1", "c:/apps/gone.exe#1"]


def test_windows_own_programs_and_this_one_are_not_closed():
    import os

    tray, _ = started()
    tray._take(icon(1, "C:/Windows/explorer.exe"))
    tray._take(icon(2, "C:/Apps/Corium.exe", pid=os.getpid()))
    tray._take(icon(3, "C:/Apps/Steam.exe"))
    assert [r["closable"] for r in tray.model.rows] == [False, False, True]
    tray.close("c:/windows/explorer.exe#1")
    assert tray.events == []


def test_a_click_is_sent_only_to_an_icon_that_listens(monkeypatch):
    monkeypatch.setattr("trayium.icons.WINDOWS", False)
    tray, _ = started()
    tray._take(icon(1, "C:/Apps/A.exe"))
    tray._take({"set": {**icon(2, "C:/Apps/B.exe")["set"], "message": 0}})
    tray.click("c:/apps/a.exe#1", "right")
    tray.click("c:/apps/b.exe#1", "left")
    assert tray.events == [("right", "c:/apps/a.exe#1")]


def test_a_helper_that_stops_is_started_again():
    tray, made = started()
    tray._take(icon(1, "C:/Apps/A.exe"))
    tray._take({"stopped": 1})
    assert tray.model.rows == [] and tray._again.isActive()
    tray._again.stop()
    tray.start()
    assert len(made) == 2
    tray.refresh()
    assert made[1].asked == ["refresh"]
    tray.stop()
    assert made[1].closed and not tray._again.isActive()
    tray._take({"stopped": 0})  # its reading thread ends after stop: not started again
    assert not tray._again.isActive()


def test_another_tray_in_front_is_named():
    tray, _ = started()
    seen = []
    tray.rivalChanged.connect(lambda: seen.append(tray.rival))
    tray._take({"rival": "C:/Tools/notthere.exe"})
    tray._take({"rival": ""})
    assert seen == ["Notthere", ""]


def test_service_behind_a_process():
    processes = {10: (5, "tool.exe"), 5: (4, "toolsvc.exe"), 4: (1, "services.exe"), 20: (7, "x.exe"), 7: (1, "svchost.exe")}
    assert service_of(10, processes, {5: ["ToolService"]}) == "ToolService"
    assert service_of(20, processes, {7: ["Shared"]}) == ""
    assert service_of(99, processes, {}) == ""


@pytest.mark.parametrize(("anchor", "below"), [(QRect(1500, 0, 30, 28), False), (QRect(1650, 1040, 20, 20), True)])
def test_window_stays_on_the_screen(anchor, below):
    screen = QRect(0, 36, 1707, 1031)
    area, properties = place(anchor, screen)
    assert properties["fromBottom"] is below and screen.contains(area)
    assert area.left() + properties["pointX"] == anchor.center().x()


def test_every_text_exists_in_every_language():
    folder = HERE / "lang"
    languages = {p.stem: json.loads(p.read_text(encoding="utf-8")) for p in folder.glob("*.json")}
    keys = set(languages["en"])
    assert all(set(texts) == keys for texts in languages.values())
    used = set()
    for qml in (HERE / "qml").glob("*.qml"):
        text = qml.read_text(encoding="utf-8")
        used |= {k for k in keys if f"t.{k}" in text}
    assert used >= keys - {"_name", "tray_open", "size_small", "size_normal", "size_large"}  # the sizes: "size_" + the choice


def test_manifest():
    manifest = Manifest.load(HERE / "module.json")
    assert manifest.entry == "trayium.main:Trayium" and manifest.id == "trayium"
    assert Path(HERE / manifest.icon).is_file()


def test_pointers_are_64_bit():
    assert ctypes.sizeof(ctypes.c_void_p) == 8


def test_a_white_icon_is_seen_on_a_light_card_too():
    from PySide6.QtCore import QBuffer, QByteArray, QRect
    from PySide6.QtGui import QColor, QImage, QPainter

    from trayium.icons import seen_on_both

    def icon(color, spot=None, at=(5, 5, 6, 6)):
        picture = QImage(16, 16, QImage.Format.Format_ARGB32)
        picture.fill(0)
        painter = QPainter(picture)
        painter.fillRect(QRect(3, 3, 10, 10), QColor(color))
        if spot:
            painter.fillRect(QRect(*at), QColor(spot))
        painter.end()
        room = QBuffer()
        room.open(QBuffer.OpenModeFlag.WriteOnly)
        picture.save(room, "PNG")
        return "data:image/png;base64," + bytes(room.data().toBase64()).decode()

    def middle(image, x=8, y=8):
        picture = QImage.fromData(QByteArray.fromBase64(image.partition(",")[2].encode()))
        return picture.pixelColor(x, y).name(), picture.pixelColor(0, 0).alpha()

    tone, turned = seen_on_both(icon("#ffffff"))
    assert tone == "white" and middle(turned) == ("#000000", 0)  # what was empty stays empty
    tone, turned = seen_on_both(icon("#101010"))
    assert tone == "black" and middle(turned) == ("#efefef", 0)
    tone, turned = seen_on_both(icon("#ffffff", "#e03020", (9, 9, 5, 5)))  # with a red mark in its corner
    assert tone == "white" and middle(turned, 5, 5)[0] == "#000000" and middle(turned, 11, 11)[0] == "#e03020"
    for other in (icon("#2060ff", "#ffffff"), icon("#e03020"), icon("#ffffff", "#000000"), icon("#ffffff", "#2060ff", (4, 4, 8, 8)), "data:image/png;base64,", ""):
        assert seen_on_both(other) == ("", "")
