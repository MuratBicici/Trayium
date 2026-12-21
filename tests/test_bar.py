"""Trayium inside a host and its bar button, on Qt's offscreen platform: nothing appears on the screen."""

import json
import os
import subprocess
import sys
import textwrap

from iumkit.manifest import Manifest

from trayium.main import HERE


def test_manifest_brings_the_button():
    manifest = Manifest.load(HERE / "module.json")
    assert manifest.entry == "trayium.main:Trayium"
    assert [(p.id, p.capsule) for p in manifest.bar] == [("button", "right")]
    assert all((HERE / p.qml).is_file() for p in manifest.bar)


def test_inside_a_host_with_its_button(tmp_path):
    script = tmp_path / "offscreen.py"
    script.write_text(textwrap.dedent("""
        import json
        from PySide6.QtCore import Property, QObject, QPointF, Qt, QUrl
        from PySide6.QtGui import QGuiApplication
        from PySide6.QtQml import QQmlComponent, QQmlContext, QQmlEngine
        from PySide6.QtQuick import QQuickWindow
        from PySide6.QtTest import QTest
        app = QGuiApplication([])
        from iumkit.theme import Theme
        from trayium.main import HERE, Trayium

        class Host:
            theme = Theme()

        class Bar(QObject):
            height = Property(int, lambda self: 28, constant=True)

        host, bar = Host(), Bar()
        class FakeHelper:
            def __init__(self, lines, log_file, tray_class): pass
            def ask(self, command): pass
            def close(self): pass

        module = Trayium(app, host=host, start=FakeHelper)
        opened = []
        module.open_at = lambda command, anchor: opened.append((command, anchor.width()))
        engine = QQmlEngine()
        engine.addImportPath(str(__import__("pathlib").Path(__import__("iumkit").__file__).parent / "qml"))
        context = QQmlContext(engine.rootContext())
        values = {**module.piece_context(), "bar": bar}
        for name, value in values.items():
            context.setContextProperty(name, value)
        component = QQmlComponent(engine, QUrl.fromLocalFile(str(HERE / module.manifest.bar[0].qml)))
        button = component.create(context)
        window = QQuickWindow()
        window.resize(200, 36)
        button.setParentItem(window.contentItem())
        app.processEvents()
        QTest.mouseClick(window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, button.mapToScene(QPointF(10, 10)).toPoint())
        app.processEvents()
        print(json.dumps({"tray": module.tray is None, "theme": module.theme is host.theme, "errors": component.errorString(),
                          "width": button.implicitWidth(), "height": button.height(), "opened": opened}))
        module.stop()
    """))
    env = {**os.environ, "QT_QPA_PLATFORM": "offscreen", "IUM_HOME": str(tmp_path / "ium")}
    done = subprocess.run([sys.executable, str(script)], env=env, capture_output=True, text=True, timeout=60, check=False)
    assert done.returncode == 0, done.stderr
    result = json.loads(done.stdout.strip().splitlines()[-1])
    assert result["tray"] and result["theme"] and result["errors"] == "", result
    assert result["width"] > 0 and result["height"] == 28
    assert result["opened"] == [["show", 20]]
