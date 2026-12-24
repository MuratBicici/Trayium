"""Trayium's window inside a host, on Qt's offscreen platform: nothing appears on the screen, the tray is not touched."""

import json
import os
import subprocess
import sys
import textwrap


def test_the_card_shows_the_icons_and_asks_before_closing(tmp_path):
    script = tmp_path / "offscreen.py"
    script.write_text(textwrap.dedent("""
        import json, time
        from PySide6.QtCore import QPointF, Qt, qInstallMessageHandler
        from PySide6.QtGui import QGuiApplication
        from PySide6.QtTest import QTest
        app = QGuiApplication([])
        warnings = []
        qInstallMessageHandler(lambda kind, where, text: warnings.append(text))
        from iumkit.theme import Theme
        import iumkit.outside
        iumkit.outside.OutsideClicks.start = lambda self: None  # it reads the real mouse: a click on the real screen would close this window
        import trayium.icons
        trayium.icons.WINDOWS = False  # clicks and closing are written down, not done
        from trayium.main import Trayium

        class Host:
            theme = Theme()

        class FakeHelper:
            def __init__(self, lines, log_file, tray_class): pass
            def ask(self, command): pass
            def close(self): pass

        def events(seconds):
            end = time.monotonic() + seconds
            while time.monotonic() < end:
                app.processEvents()

        module = Trayium(app, host=Host(), start=FakeHelper)
        tray = module.tray_icons
        dot = "data:image/svg+xml;utf8," + "<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 4 4'><rect width='4' height='4' fill='red'/></svg>"
        for n, exe in enumerate(["C:/Apps/One.exe", "C:/Apps/Two.exe", "C:/Windows/explorer.exe"], 1):
            tray._take({"set": {"id": n, "hwnd": n, "uid": 1, "guid": "", "exe": exe, "pid": 50 + n, "message": 0x8000, "version": 4,
                                "tip": f"Tip {n}", "hidden": False, "image": dot}})
        module.handle("show")
        events(1.0)
        root = module.window.root()
        window = root.window()
        def tree(item):
            yield item
            for child in item.childItems():
                yield from tree(child)
        def named(name):
            return [i for i in tree(root) if i.objectName() == name]
        icons = sorted(named("icon"), key=lambda i: i.property("place"))
        [card] = named("card")
        def at(item):
            return item.mapToScene(QPointF(item.width() / 2, item.height() / 2)).toPoint()
        result = {"icons": [i.property("key") for i in icons], "card": [card.width(), card.height()]}
        QTest.mouseClick(window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, at(icons[0]))
        QTest.mouseClick(window, Qt.MouseButton.MiddleButton, Qt.KeyboardModifier.NoModifier, at(icons[2]))  # Explorer: not asked
        result["explorer_asked"] = root.property("asked")
        QTest.mouseClick(window, Qt.MouseButton.MiddleButton, Qt.KeyboardModifier.NoModifier, at(icons[1]))
        events(0.5)
        result["asked"] = root.property("asked")
        result["taller"] = card.height() - result["card"][1]
        [button] = named("closeProgram")
        QTest.mouseClick(window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, at(button))
        events(0.5)
        result["events"] = tray.events
        module.window.call("dismiss")
        events(0.6)
        result["closed"] = not module.window.isVisible()
        result["warnings"] = [w for w in warnings if "qml" in w.lower() or "binding" in w.lower()]
        module.stop()
        print(json.dumps(result))
    """))
    env = {**os.environ, "QT_QPA_PLATFORM": "offscreen", "IUM_HOME": str(tmp_path / "ium")}
    done = subprocess.run([sys.executable, str(script)], env=env, capture_output=True, text=True, timeout=60, check=False)
    assert done.returncode == 0, done.stderr
    result = json.loads(done.stdout.strip().splitlines()[-1])
    assert result["warnings"] == [], result["warnings"]
    assert result["icons"] == ["c:/apps/one.exe#1", "c:/apps/two.exe#1", "c:/windows/explorer.exe#1"]
    assert result["card"][0] == 3 * 46 + 20 and result["card"][1] > 46
    assert result["explorer_asked"] == "" and result["asked"] == "c:/apps/two.exe#1" and result["taller"] > 60
    assert result["events"] == [["left", "c:/apps/one.exe#1"], ["close", "c:/apps/two.exe#1"]]
    assert result["closed"]
