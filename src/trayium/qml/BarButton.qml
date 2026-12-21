import QtQuick
import Ium

// Trayium's bar piece: a small arrow that opens the tray icons under it
Item {
    id: button
    objectName: "trayiumButton"
    readonly property color ink: hover.hovered ? theme.colors.accent : theme.colors.text
    implicitWidth: 20  // the arrow's ink 6 px in from either edge, as in the pieces beside it
    height: bar.height
    HoverHandler { id: hover }
    Image {
        anchors.centerIn: parent
        width: 14; height: 14
        sourceSize: Qt.size(Math.ceil(14 * Screen.devicePixelRatio), Math.ceil(14 * Screen.devicePixelRatio))
        smooth: true
        // SVG, so it stays sharp at every scale (QtQuick.Shapes empties when the window gives its memory back)
        source: "data:image/svg+xml;utf8," + encodeURIComponent(
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path d="M5 9 L12 16 L19 9" fill="none" stroke="'
            + String(Qt.rgba(button.ink.r, button.ink.g, button.ink.b, 1)) + '" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"/></svg>')
        scale: mouse.pressed ? 0.85 : 1
        Behavior on scale { NumberAnimation { duration: 120; easing.type: Easing.OutCubic } }
    }
    MouseArea {
        id: mouse
        anchors.fill: parent
        cursorShape: Qt.PointingHandCursor
        onClicked: {
            const p = button.mapToGlobal(0, 0)
            module.open("show", p.x, p.y, button.width, button.height)
        }
    }
}
