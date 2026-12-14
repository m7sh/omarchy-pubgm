import QtQuick
import qs.Commons
import qs.Commons as Commons
import qs.Ui
import "Model.js" as Model

BarWidget {
  id: root
  moduleName: "mush.pubgm"

  // Null means follow live starred-event activity; boolean overrides for preview.
  property var activeOverride: null

  readonly property bool vertical: root.bar ? root.bar.vertical === true : false
  readonly property int barSize: root.bar ? root.bar.barSize : Style.bar.sizeHorizontal
  readonly property bool panelOpened: panelLoader.item ? panelLoader.item.opened === true : false
  readonly property int followedCount: panelLoader.item ? panelLoader.item.followedCount : 0
  readonly property int followedOngoingCount: panelLoader.item ? panelLoader.item.followedOngoingCount : 0
  readonly property bool hasFollowedActivity: activeOverride !== null
    ? (activeOverride === true)
    : (followedOngoingCount > 0)

  Commons.Translations { id: strings; directory: Qt.resolvedUrl("i18n") }

  function injectPanel() {
    var target = panelLoader.item
    if (!target) return
    if ("bar" in target) target.bar = root.bar
    if ("settings" in target) target.settings = root.settings
    if ("anchorItem" in target) target.anchorItem = button
    if ("hostWidget" in target) target.hostWidget = root
  }

  function refresh() {
    if (panelLoader.item && panelLoader.item.refresh) panelLoader.item.refresh(true)
  }

  function togglePanel() {
    if (panelLoader.item && panelLoader.item.toggle) panelLoader.item.toggle()
  }

  readonly property bool opened: panelOpened

  function open() {
    if (panelLoader.item && panelLoader.item.openFromHotkey) panelLoader.item.openFromHotkey()
  }

  function close() {
    if (panelLoader.item && panelLoader.item.close) panelLoader.item.close()
  }

  readonly property bool popoutSwitchClosing: panelLoader.item ? panelLoader.item.popoutSwitchClosing === true : false

  function closeForPopoutSwitch() {
    if (panelLoader.item && panelLoader.item.closeForPopoutSwitch) panelLoader.item.closeForPopoutSwitch()
  }

  implicitWidth: button.implicitWidth
  implicitHeight: button.implicitHeight

  onBarChanged: injectPanel()
  onSettingsChanged: injectPanel()

  Loader {
    id: panelLoader
    active: true
    source: Qt.resolvedUrl("Panel.qml")
    visible: false
    onLoaded: {
      root.injectPanel()
      Qt.callLater(root.injectPanel)
    }
  }

  BarIconButton {
    id: button
    anchors.fill: parent
    bar: root.bar
    text: "\u{F0538}"
    active: root.hasFollowedActivity
    tooltipText: root.followedOngoingCount > 0
      ? Model.sanitizePlain(strings.tn("tooltip.followingLive", root.followedOngoingCount).arg(Commons.I18n.formatNumber(root.followedOngoingCount)), 80)
      : (root.followedCount > 0
          ? Model.sanitizePlain(strings.tn("tooltip.following", root.followedCount).arg(Commons.I18n.formatNumber(root.followedCount)), 80)
          : Model.sanitizePlain(strings.t("tooltip.none"), 80))

    onPressed: function(mouseButton) {
      if (!root.bar) return
      if (mouseButton === Qt.RightButton || mouseButton === Qt.MiddleButton) {
        root.refresh()
      } else {
        root.togglePanel()
      }
    }
  }
}
