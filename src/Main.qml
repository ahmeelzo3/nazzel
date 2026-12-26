import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts

ApplicationWindow {
    id: win
    required property var backend
    required property var videos
    required property url logo
    readonly property var s: backend.state
    readonly property color accent: "#A78BFA"
    readonly property color ink: "#1B1038"
    readonly property color panel: "#171C25"
    readonly property color field: "#0F1218"
    readonly property color line: "#2B3342"
    readonly property color fg: "#EEF2F7"
    readonly property color muted: "#9AA6B8"

    visible: true
    width: 1100; height: 760
    minimumWidth: 960; minimumHeight: 660
    title: "Nazzel"
    color: field
    font.family: "Segoe UI"
    font.pixelSize: 14

    component Btn: Button {
        id: b
        property bool primary: false
        property color edge: win.line
        implicitHeight: 40
        leftPadding: 16; rightPadding: 16
        opacity: enabled ? 1 : 0.45
        contentItem: Text {
            text: b.text; font.family: win.font.family; font.pixelSize: 14
            font.bold: b.primary
            color: b.primary ? win.ink : win.fg
            horizontalAlignment: Text.AlignHCenter
            verticalAlignment: Text.AlignVCenter
        }
        background: Rectangle {
            radius: 10
            color: b.primary ? (b.hovered ? "#BBA5FB" : win.accent)
                             : (b.hovered ? win.line : "transparent")
            border.color: b.primary ? "transparent" : b.edge
            Behavior on color { ColorAnimation { duration: 120 } }
        }
    }

    component Field: TextField {
        id: f
        implicitHeight: 40
        leftPadding: 12
        color: win.fg
        placeholderTextColor: win.muted
        selectionColor: win.accent; selectedTextColor: win.ink
        selectByMouse: true
        background: Rectangle {
            radius: 10; color: win.field
            border.color: f.activeFocus ? win.accent : win.line
        }
    }

    component Pick: ComboBox {
        id: c
        implicitHeight: 40
        contentItem: Text {
            leftPadding: 12; text: c.displayText; color: win.fg
            verticalAlignment: Text.AlignVCenter; elide: Text.ElideRight
        }
        indicator: Text {
            x: c.width - width - 12; anchors.verticalCenter: parent.verticalCenter
            text: "\u25BE"; color: win.muted
        }
        background: Rectangle {
            radius: 10; color: win.field
            border.color: c.popup.visible ? win.accent : win.line
        }
        delegate: ItemDelegate {
            id: d
            required property string modelData
            required property int index
            width: c.width
            highlighted: c.highlightedIndex === index
            contentItem: Text { text: d.modelData; color: d.highlighted ? win.ink : win.fg }
            background: Rectangle { radius: 6; color: d.highlighted ? win.accent : "transparent" }
        }
        popup: Popup {
            y: c.height + 4; width: c.width; padding: 4
            contentItem: ListView {
                implicitHeight: contentHeight; clip: true
                model: c.popup.visible ? c.delegateModel : null
            }
            background: Rectangle { radius: 10; color: win.panel; border.color: win.line }
        }
    }

    component Bar: Rectangle {
        property real value: 0
        property color fill: win.accent
        implicitHeight: 8; radius: 4; color: win.line
        Rectangle {
            height: parent.height; radius: 4; color: parent.fill
            width: parent.width * parent.value
            Behavior on width { NumberAnimation { duration: 180 } }
        }
    }

    component Caption: Text { color: win.muted; topPadding: 10 }

    RowLayout {
        anchors.fill: parent
        spacing: 0

        Rectangle {
            Layout.preferredWidth: 260; Layout.fillHeight: true
            color: win.panel
            ColumnLayout {
                anchors.fill: parent; anchors.margins: 20
                spacing: 8
                RowLayout {
                    spacing: 12; Layout.bottomMargin: 8
                    Image {
                        source: win.logo
                        sourceSize: Qt.size(88, 88)
                        Layout.preferredWidth: 44; Layout.preferredHeight: 44
                    }
                    Text { text: "Nazzel"; color: win.fg; font.pixelSize: 24; font.bold: true }
                }
                Caption { text: "Subtitles" }
                Field { id: subs; Layout.fillWidth: true; placeholderText: "e.g. en,ar" }
                Caption { text: "DNS" }
                Pick {
                    Layout.fillWidth: true
                    model: win.backend.dnsChoices
                    currentIndex: 1
                    onActivated: win.backend.setDns(currentText)
                }
                Btn {
                    Layout.fillWidth: true
                    text: win.s.testing ? "Testing..." : "Test connection"
                    enabled: !win.s.testing
                    onClicked: win.backend.testConnection()
                }
                Caption { text: "Save to" }
                Field {
                    Layout.fillWidth: true
                    text: win.s.outDir
                    onTextEdited: win.backend.setOutDir(text)
                }
                Btn { Layout.fillWidth: true; text: "Browse"; onClicked: win.backend.browse() }
                Item { Layout.fillHeight: true }
            }
        }

        ColumnLayout {
            Layout.fillWidth: true; Layout.fillHeight: true
            Layout.margins: 20
            spacing: 10

            RowLayout {
                spacing: 10
                Field {
                    id: link
                    Layout.fillWidth: true; implicitHeight: 48
                    placeholderText: "Paste a playlist or video link"
                    onAccepted: win.backend.load(text)
                }
                Pick {
                    Layout.preferredWidth: 180; implicitHeight: 48
                    model: win.backend.qualities
                    currentIndex: 3
                    enabled: !win.s.busy
                    onActivated: win.backend.setQuality(currentText)
                }
                Btn {
                    primary: true; implicitHeight: 48; Layout.preferredWidth: 110
                    text: win.s.loading ? "Loading..." : "Load"
                    enabled: !win.s.loading && !win.s.busy
                    onClicked: win.backend.load(link.text)
                }
            }

            RowLayout {
                spacing: 8
                Text {
                    Layout.fillWidth: true; text: win.s.playlistTitle; color: win.fg; textFormat: Text.PlainText
                    font.pixelSize: 17; font.bold: true; elide: Text.ElideRight
                }
                Text { text: win.s.summary; color: win.muted }
                Btn { text: "Select all"; implicitHeight: 34; onClicked: win.backend.pickAll(true) }
                Btn { text: "Select none"; implicitHeight: 34; onClicked: win.backend.pickAll(false) }
            }

            ListView {
                id: list
                Layout.fillWidth: true; Layout.fillHeight: true
                clip: true
                spacing: 8
                model: win.videos
                reuseItems: true
                boundsBehavior: Flickable.StopAtBounds
                ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded }

                Text {
                    anchors.centerIn: parent
                    visible: list.count === 0
                    text: win.s.loading ? "Reading playlist..." : "Paste a link and press Load"
                    color: win.muted
                }

                delegate: Rectangle {
                    id: card
                    required property int index
                    required property string number
                    required property string title
                    required property string duration
                    required property string sizeText
                    required property string thumb
                    required property bool picked
                    required property string state
                    required property bool failed

                    width: list.width - 14
                    height: 76
                    radius: 12
                    color: hover.hovered ? "#1D2330" : win.panel

                    HoverHandler { id: hover }
                    TapHandler { onTapped: win.backend.toggle(card.index) }

                    RowLayout {
                        anchors.fill: parent; anchors.leftMargin: 14; anchors.rightMargin: 14
                        spacing: 14
                        Rectangle {
                            Layout.preferredWidth: 20; Layout.preferredHeight: 20; radius: 5
                            color: card.picked ? win.accent : "transparent"
                            border.color: card.picked ? win.accent : win.muted
                            Text {
                                anchors.centerIn: parent; visible: card.picked
                                text: "\u2713"; color: win.ink; font.bold: true
                            }
                        }
                        Rectangle {
                            Layout.preferredWidth: 107; Layout.preferredHeight: 60
                            radius: 8; color: win.line; clip: true
                            Text { anchors.centerIn: parent; text: "\u25B6"; color: win.muted }
                            Image {
                                anchors.fill: parent
                                source: card.thumb
                                asynchronous: true
                                sourceSize: Qt.size(214, 120)
                                fillMode: Image.PreserveAspectCrop
                            }
                        }
                        ColumnLayout {
                            Layout.fillWidth: true
                            spacing: 4
                            Text {
                                Layout.fillWidth: true; elide: Text.ElideRight
                                text: card.number + " \u00B7 " + card.title; color: win.fg
                                textFormat: Text.PlainText
                            }
                            Text {
                                text: card.duration + "   \u00B7   " + card.sizeText
                                color: win.muted; font.pixelSize: 13
                            }
                        }
                        Text { text: card.state; color: card.failed ? "#FCA5A5" : win.accent }
                    }
                }
            }

            Rectangle {
                Layout.fillWidth: true
                implicitHeight: panelColumn.implicitHeight + 24
                radius: 14; color: win.panel
                ColumnLayout {
                    id: panelColumn
                    anchors.fill: parent; anchors.margins: 12
                    spacing: 6
                    RowLayout {
                        Text {
                            Layout.fillWidth: true; text: win.s.status; color: win.fg
                            elide: Text.ElideRight; textFormat: Text.PlainText
                        }
                        Text { text: win.s.fileInfo; color: win.muted }
                    }
                    Bar { Layout.fillWidth: true; value: win.s.fileProgress }
                    Text { text: win.s.overallText; color: win.muted }
                    Bar { Layout.fillWidth: true; value: win.s.overallProgress; fill: "#60A5FA" }
                    RowLayout {
                        spacing: 10; Layout.topMargin: 4
                        Btn {
                            primary: true; Layout.fillWidth: true
                            text: "Download selected"
                            enabled: win.s.canDownload
                            onClicked: win.backend.download(subs.text)
                        }
                        Btn {
                            text: "Cancel"; edge: "#F87171"; Layout.preferredWidth: 110
                            enabled: win.s.busy
                            onClicked: win.backend.cancel()
                        }
                        Btn { text: "Open folder"; onClicked: win.backend.openFolder() }
                    }
                }
            }

            Rectangle {
                Layout.fillWidth: true; Layout.preferredHeight: 60
                radius: 10; color: "#0A0C10"
                ScrollView {
                    anchors.fill: parent; anchors.margins: 4
                    TextArea {
                        readOnly: true; text: win.s.log; color: win.muted
                        textFormat: TextEdit.PlainText
                        font.family: "Consolas"; font.pixelSize: 12
                        wrapMode: TextArea.Wrap; background: null
                        onTextChanged: cursorPosition = length
                    }
                }
            }
        }
    }
}
