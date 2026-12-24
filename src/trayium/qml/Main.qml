import QtQuick
import Ium

// The tray icons in a small card that grows from the button that opened it.
// Left click and right click go to the program as from the Windows tray; drag to reorder; middle click asks to close the program.
Item {
    id: root
    readonly property var t: i18n.t
    readonly property var c: theme.colors
    readonly property int count: icons.count
    readonly property int columns: Math.max(3, Math.min(5, count))
    readonly property real cell: ({ small: 38, large: 56 })[settings.values.size] || 46
    property bool fromBottom: false
    property real pointX: width / 2           // under the button: the card grows from there
    property string panel: ""                 // "" or "settings"
    property bool active: false
    property real shown: 0
    property real arrival: 0
    property var order: tray.order
    property string dragged: ""
    property string hovered: ""
    property string asked: ""                 // the icon whose program the question is about
    property string askedName: ""
    property string askedWay: "normal"        // normal, admin, service
    property string notClosed: ""
    Connections { target: tray; function onNotClosed(name) { root.asked = ""; root.notClosed = name } }

    function faded(hex, a) { const q = Qt.color(hex); return Qt.rgba(q.r, q.g, q.b, a) }
    function fill(text, key, value) { return text.replace("{" + key + "}", value) }

    // --- called by the window ---
    function prepare() {
        closing.stop(); shown = 0; arrival = 0; panel = ""; hovered = ""; asked = ""; notClosed = ""; dragged = ""
        order = Qt.binding(() => tray.order); active = true; forceActiveFocus(); opening.restart()
    }
    function dismiss() { if (!active) return; active = false; opening.stop(); closing.restart() }
    function focusLost() { if (active && shown > 0.9) dismiss() }

    ParallelAnimation {
        id: opening
        NumberAnimation { target: root; property: "shown"; to: 1; duration: 420; easing.type: Easing.OutQuint }
        NumberAnimation { target: root; property: "arrival"; from: 0; to: 1; duration: 620 }
    }
    SequentialAnimation {
        id: closing
        NumberAnimation { target: root; property: "shown"; to: 0; duration: 170; easing.type: Easing.InCubic }
        ScriptAction { script: trayium.closed() }
    }

    component Button: Rectangle {
        id: button
        property string text
        property bool strong: false
        signal pressed()
        height: 34; radius: press.containsMouse ? 11 : 17
        color: strong ? (press.containsMouse ? root.c.accent2 : root.c.accent) : (press.containsMouse ? root.c.border : root.c.hover)
        Behavior on radius { NumberAnimation { duration: 180 } }
        Behavior on color { ColorAnimation { duration: 140 } }
        Label { anchors.centerIn: parent; text: button.text; font.pixelSize: 13; color: button.strong ? root.c.base : root.c.text }
        MouseArea { id: press; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor; onClicked: button.pressed() }
    }

    MouseArea { anchors.fill: parent; onClicked: root.dismiss() }
    Rectangle {
        id: card
        objectName: "card"
        // The question grows with the card; if both had their own animation, the text would show first
        property real gridHeight: root.panel ? Math.min(root.height - 16, options.wanted + 20) : (root.count ? Math.ceil(root.count / root.columns) * root.cell + 20 : 60) + head.height
        Behavior on gridHeight { enabled: root.arrival === 1; NumberAnimation { duration: 260; easing.type: Easing.OutCubic } }
        width: root.panel ? 320 : root.columns * root.cell + 20
        Behavior on width { enabled: root.arrival === 1; NumberAnimation { duration: 260; easing.type: Easing.OutCubic } }
        height: gridHeight + (root.panel ? 0 : question.height)
        x: Math.max(8, Math.min(root.width - width - 8, root.pointX - width / 2))
        y: root.fromBottom ? root.height - height - 8 + (1 - root.shown) * 30 : 8 - (1 - root.shown) * 30
        opacity: Math.min(1, root.shown * 1.4); scale: 0.88 + 0.12 * root.shown
        transformOrigin: root.fromBottom ? Item.Bottom : Item.Top
        radius: 22; border { width: 1; color: root.c.border }
        gradient: Gradient {
            GradientStop { position: 0; color: Qt.tint(root.c.base, root.faded(root.c.accent, theme.light ? 0.035 : 0.12)) }
            GradientStop { position: 1; color: root.c.base }
        }
        clip: true
        MouseArea { anchors.fill: parent; onClicked: { root.asked = ""; root.notClosed = ""; root.forceActiveFocus() } }

        // --- ICONS ---
        Item {
            id: head
            x: 14; y: 8; width: parent.width - 22; height: 30
            opacity: root.panel ? 0 : 1; visible: opacity > 0
            Behavior on opacity { NumberAnimation { duration: 160 } }
            Label { anchors.verticalCenter: parent.verticalCenter; dim: true; text: root.t.title }
            Pill { objectName: "settingsButton"; icon: "settings"; implicitHeight: 28; anchors { right: parent.right; verticalCenter: parent.verticalCenter } onClicked: root.panel = "settings" }
        }
        Label {
            anchors { horizontalCenter: parent.horizontalCenter; top: head.bottom; topMargin: 12 }
            visible: root.count === 0 && !root.panel; dim: true
            width: Math.min(implicitWidth, card.width - 28); wrapMode: Text.Wrap; horizontalAlignment: Text.AlignHCenter
            text: tray.rival ? root.fill(root.t.rival, "name", tray.rival) : root.t.collecting
        }
        Item {
            id: grid
            objectName: "grid"
            x: 10; y: head.y + head.height + 2
            width: root.columns * root.cell; height: Math.ceil(root.count / root.columns) * root.cell
            opacity: root.panel ? 0 : 1; visible: opacity > 0
            Behavior on opacity { NumberAnimation { duration: 160 } }
            Repeater {
                id: icons
                model: tray.icons
                Item {
                    id: icon
                    objectName: "icon"
                    required property int index
                    required property string key
                    required property string name
                    required property string tip
                    required property string image
                    required property bool closable
                    required property string tone         // a plain white or black icon: turned round where it could not be seen
                    required property string turned
                    readonly property int place: { const i = root.order.indexOf(key); return i < 0 ? index : i }
                    readonly property bool lifted: root.dragged === key
                    readonly property bool hovered: root.hovered === key && !root.dragged
                    readonly property real placeX: (place % root.columns) * root.cell
                    readonly property real placeY: Math.floor(place / root.columns) * root.cell
                    property bool ready: false            // the first placement does not slide
                    property real dragX: 0
                    property real dragY: 0
                    width: root.cell; height: root.cell; z: lifted ? 10 : 0
                    x: lifted ? dragX : placeX; y: lifted ? dragY : placeY
                    Component.onCompleted: ready = true
                    Behavior on x { enabled: icon.ready && !icon.lifted && root.active; NumberAnimation { duration: 260; easing.type: Easing.OutCubic } }
                    Behavior on y { enabled: icon.ready && !icon.lifted && root.active; NumberAnimation { duration: 260; easing.type: Easing.OutCubic } }
                    // one after another as the card opens
                    readonly property real arrived: { const k = Math.max(0, Math.min(1, (root.arrival - place * 0.028) / 0.5)); return 1 - Math.pow(1 - k, 3) }
                    opacity: arrived
                    Rectangle {
                        anchors { fill: parent; margins: 2 }
                        radius: mouse.pressed || icon.lifted ? 17 : icon.hovered ? 15 : 12
                        color: root.faded(root.c.accent, icon.lifted ? 0.30 : 0.20)
                        border { width: root.asked === icon.key ? 1.5 : 0; color: root.c.accent2 }
                        opacity: icon.hovered || icon.lifted || root.asked === icon.key ? 1 : 0
                        scale: opacity ? 1 : 0.8
                        Behavior on opacity { NumberAnimation { duration: 130 } }
                        Behavior on scale { NumberAnimation { duration: 200; easing.type: Easing.OutCubic } }
                        Behavior on radius { NumberAnimation { duration: 180 } }
                    }
                    Crisp {
                        anchors.centerIn: parent; size: Math.round(root.cell * 0.48)
                        source: icon.tone === (theme.light ? "white" : "black") ? icon.turned : icon.image; fillMode: Image.PreserveAspectFit
                        scale: (0.5 + 0.5 * icon.arrived) * (icon.lifted ? 1.25 : mouse.pressed ? 0.86 : icon.hovered ? 1.12 : 1)
                        Behavior on scale { enabled: root.arrival === 1; NumberAnimation { duration: 220; easing.type: Easing.OutBack } }
                    }
                    MouseArea {
                        id: mouse
                        anchors.fill: parent; hoverEnabled: true; preventStealing: true; cursorShape: Qt.PointingHandCursor
                        acceptedButtons: Qt.LeftButton | Qt.RightButton | Qt.MiddleButton
                        property point start
                        property bool moved: false
                        onEntered: { root.hovered = icon.key; nameTag.show(icon) }
                        onExited: if (root.hovered === icon.key) root.hovered = ""
                        onPressed: e => { start = Qt.point(e.x, e.y); moved = false }
                        onPositionChanged: e => {
                            if (!pressed || !(e.buttons & Qt.LeftButton)) return
                            if (!moved && Math.abs(e.x - start.x) + Math.abs(e.y - start.y) < 9) return
                            const p = mapToItem(grid, e.x, e.y)
                            icon.dragX = p.x - start.x; icon.dragY = p.y - start.y
                            if (!moved) { moved = true; root.asked = ""; root.dragged = icon.key }
                            const column = Math.max(0, Math.min(root.columns - 1, Math.floor(p.x / root.cell))), line = Math.max(0, Math.floor(p.y / root.cell))
                            const target = Math.min(root.count - 1, line * root.columns + column)
                            if (target !== icon.place) {
                                const list = Array.from(root.order)
                                list.splice(list.indexOf(icon.key), 1); list.splice(target, 0, icon.key)
                                root.order = list
                            }
                        }
                        onReleased: if (moved) { root.dragged = ""; tray.setOrder(root.order); root.order = Qt.binding(() => tray.order) }
                        onCanceled: if (moved) { root.dragged = ""; root.order = Qt.binding(() => tray.order) }
                        onClicked: e => {
                            if (moved) return
                            if (e.button === Qt.MiddleButton) {
                                if (icon.closable && settings.values.middle_close) { root.notClosed = ""; root.askedName = icon.name; root.askedWay = tray.way(icon.key); root.asked = icon.key }
                                return
                            }
                            root.asked = ""
                            tray.click(icon.key, e.button === Qt.RightButton ? "right" : "left")
                        }
                        onDoubleClicked: e => { if (e.button === Qt.LeftButton) tray.click(icon.key, "double") }
                    }
                }
            }
        }

        // --- MIDDLE CLICK: THE QUESTION ---
        Item {
            id: question
            readonly property bool failed: root.notClosed !== "" && !root.asked
            // While it closes, the last height stays, so the text does not change at once
            property real full: 76
            readonly property real needed: failed || root.askedWay === "normal" ? 76 : 112
            onNeededChanged: if (root.asked || failed) full = needed
            Connections { target: root; function onAskedChanged() { if (root.asked) question.full = question.needed } }
            anchors { left: parent.left; right: parent.right; bottom: parent.bottom }
            height: !root.panel && (root.asked || failed) ? full : 0; clip: true
            Behavior on height { NumberAnimation { duration: 280; easing.type: Easing.OutCubic } }
            Item {  // the card grows first; the text and the buttons show once there is room
                width: parent.width; height: question.full
                opacity: Math.max(0, (question.height / question.full - 0.82) / 0.18)
                Label {
                    x: 14; width: parent.width - 28; horizontalAlignment: Text.AlignHCenter; elide: Text.ElideRight; font.pixelSize: 13
                    text: question.failed ? root.fill(root.t.not_closed, "name", root.notClosed) : root.fill(root.t.close_ask, "name", root.askedName)
                }
                Label {
                    x: 14; y: 21; width: parent.width - 28; visible: question.full > 100; dim: true
                    horizontalAlignment: Text.AlignHCenter; wrapMode: Text.Wrap; maximumLineCount: 2; font.pixelSize: 11
                    text: root.askedWay === "service" ? root.t.runs_as_service : root.t.runs_as_admin
                }
                Row {
                    x: 12; y: question.full - 48; width: parent.width - 24; spacing: 6
                    Button { width: question.failed ? parent.width : (parent.width - 6) / 2; text: question.failed ? root.t.ok : root.t.cancel; onPressed: { root.asked = ""; root.notClosed = "" } }
                    Button { objectName: "closeProgram"; width: (parent.width - 6) / 2; visible: !question.failed; text: root.t.close_program; strong: true; onPressed: { tray.close(root.asked); root.asked = "" } }
                }
            }
        }

        // --- SETTINGS ---
        SettingsPage {
            id: options
            objectName: "settingsPage"
            x: 14; y: 10; width: parent.width - 28; height: parent.height - 20; titleSize: 18; spacing: 12; settingsCorner: 14
            opacity: root.panel ? 1 : 0; visible: opacity > 0
            Behavior on opacity { NumberAnimation { duration: 160 } }
            onBack: { root.panel = ""; root.forceActiveFocus() }
            SettingsGroup {
                title: root.t.title
                SettingChoice { key: "size"; text: root.t.icon_size; options: ["small", "normal", "large"].map(k => ({ id: k, name: root.t["size_" + k] })) }
                SettingSwitch { key: "middle_close"; text: root.t.middle_close; hint: root.t.middle_close_hint }
            }
        }
    }

    // --- THE NAME UNDER THE POINTER ---
    Rectangle {
        id: nameTag
        property Item icon: null
        property string text: ""
        function show(o) { const first = opacity < 0.05; icon = o; slideX.enabled = !first; slideY.enabled = !first }
        readonly property bool wanted: root.hovered !== "" && !root.dragged && !root.asked && !root.notClosed && !root.panel && root.active
        onIconChanged: if (icon) text = Qt.binding(() => nameTag.icon ? nameTag.icon.tip : "")
        width: Math.min(260, measure.implicitWidth) + 24; height: written.implicitHeight + 14; radius: Math.min(height / 2, 14)
        color: root.c.text; opacity: wanted ? 1 : 0
        x: icon ? Math.max(6, Math.min(root.width - width - 6, card.x + grid.x + icon.placeX + root.cell / 2 - width / 2)) : 0
        readonly property real rowTop: icon ? card.y + grid.y + icon.placeY : 0
        // On the side away from the button; on the other one when the window ends there
        readonly property bool above: root.fromBottom ? rowTop - height - 1 >= 4 : rowTop + root.cell + 1 + height > root.height - 4
        y: above ? rowTop - height - 1 : rowTop + root.cell + 1
        Behavior on opacity { NumberAnimation { duration: 140 } }
        Behavior on x { id: slideX; NumberAnimation { duration: 200; easing.type: Easing.OutCubic } }
        Behavior on y { id: slideY; NumberAnimation { duration: 200; easing.type: Easing.OutCubic } }
        Text { id: measure; visible: false; text: nameTag.text; font: written.font; textFormat: Text.PlainText }
        Label {
            id: written
            anchors.centerIn: parent; width: parent.width - 24; wrapMode: Text.Wrap; maximumLineCount: 4; elide: Text.ElideRight
            text: nameTag.text; font.pixelSize: 12; color: root.c.base; horizontalAlignment: Text.AlignHCenter
        }
    }

    focus: true
    Keys.onEscapePressed: {
        if (panel) { panel = ""; forceActiveFocus() }
        else if (asked || notClosed) { asked = ""; notClosed = "" }
        else dismiss()
    }
}
