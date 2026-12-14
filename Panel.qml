import QtQuick
import QtQuick.Layouts
import Quickshell
import Quickshell.Io
import qs.Commons
import qs.Commons as Commons
import qs.Ui
import "Model.js" as Model

Panel {
  id: root
  moduleName: "mush.pubgm"
  ipcTarget: "mush.pubgm"
  manageIpc: false

  property var anchorItem: null
  property var hostWidget: null
  readonly property var barIdentity: hostWidget || root

  readonly property color fg: Commons.Color.popups.text
  readonly property color bg: Commons.Color.popups.background
  readonly property bool isDarkPopup: (bg.r * 0.299 + bg.g * 0.587 + bg.b * 0.114) < 0.5
  readonly property color dimFg: Qt.darker(fg, 1.45)
  readonly property color accentColor: Commons.Color.accent
  readonly property color urgentColor: Commons.Color.urgent
  readonly property string fontFamily: root.bar ? root.bar.fontFamily : Style.font.family
  readonly property string scriptPath: decodeURIComponent(
    Qt.resolvedUrl("scripts/pubgm_fetch.py").toString().replace(/^file:\/\//, "")
  )
  readonly property string statePath: (
    Quickshell.env("XDG_STATE_HOME") || (Quickshell.env("HOME") + "/.local/state")
  ) + "/omarchy/mush.pubgm-follows.json"

  Commons.Translations { id: strings; directory: Qt.resolvedUrl("i18n") }

  // Settings from shell.json / manifest schema
  readonly property bool autoRefresh: root.setting("autoRefresh", true) !== false
  readonly property int refreshMinutes: Math.max(5, Math.min(120, parseInt(root.setting("refreshMinutes", 15), 10) || 15))
  readonly property string minTier: String(root.setting("minTier", "All Tiers"))
  readonly property bool includeBgmi: root.setting("includeBgmi", true) !== false
  readonly property int maxRows: Math.max(8, Math.min(32, parseInt(root.setting("maxRows", 16), 10) || 16))

  // State
  property var followedPages: []
  property var allTournaments: []
  property string phaseFilter: "all"
  property string selectedPage: ""
  property string selectedTeamName: ""
  property var standingsData: null
  property int selectedStageIndex: 0
  property bool loadingList: false
  property bool loadingStandings: false
  property string errorMessage: ""
  property double lastFetchedAtSec: 0
  property double nowMs: Date.now()

  readonly property int followedCount: followedPages.length
  readonly property var filteredTournaments: Model.filterTournaments(
    allTournaments, phaseFilter, minTier, includeBgmi, followedPages
  )
  readonly property var allFilteredForCount: Model.filterTournaments(
    allTournaments, "all", minTier, includeBgmi, followedPages
  )
  readonly property int followedOngoingCount: Model.countFollowedOngoing(allFilteredForCount, followedPages)
  readonly property var selectedTournament: {
    for (var i = 0; i < allFilteredForCount.length; ++i) {
      if (allFilteredForCount[i].page === selectedPage) return allFilteredForCount[i]
    }
    return null
  }
  readonly property bool isSelectedLive: !!(selectedTournament && selectedTournament.phase === "ongoing")
  readonly property bool isSelectedFollowed: Model.isFollowed(followedPages, selectedPage)
  readonly property var tournamentOptions: Model.buildTournamentOptions(filteredTournaments, followedPages)
  readonly property var stages: (standingsData && Array.isArray(standingsData.stages)) ? standingsData.stages : []
  readonly property var stageOptions: Model.buildStageOptions(stages)
  readonly property var currentStage: (selectedStageIndex >= 0 && selectedStageIndex < stages.length)
    ? stages[selectedStageIndex] : null
  readonly property var currentRows: currentStage
    ? Model.sanitizeStageRows(currentStage.rows, maxRows) : []
  readonly property var currentParticipants: standingsData
    ? Model.sanitizeParticipants(standingsData.participants, 48) : []
  readonly property bool inTeamView: selectedTeamName !== ""
  readonly property var selectedParticipant: Model.findByTeamName(currentParticipants, selectedTeamName)
  readonly property var selectedTeamRow: Model.findByTeamName(currentRows, selectedTeamName)
  readonly property string selectedTeamIcon: root.opened
    ? Model.pickIconUrl(selectedParticipant || selectedTeamRow, root.isDarkPopup) : ""
  readonly property string selectedTeamWiki: (selectedParticipant && Model.isValidWikiPage(selectedParticipant.wikiPage))
    ? selectedParticipant.wikiPage : ""
  readonly property var selectedTeamRoster: (selectedParticipant && Array.isArray(selectedParticipant.roster))
    ? selectedParticipant.roster : []
  readonly property string teamDetailMeta: {
    var parts = []
    if (selectedTeamRow && typeof selectedTeamRow.total === "number" && selectedTeamRow.total > 0) {
      parts.push("#" + Commons.I18n.formatNumber(selectedTeamRow.rank))
      parts.push(Commons.I18n.formatNumber(selectedTeamRow.total) + " " + strings.t("col.pts"))
      if (selectedTeamRow.wwcd !== null && selectedTeamRow.wwcd > 0)
        parts.push(Commons.I18n.formatNumber(selectedTeamRow.wwcd) + " " + strings.t("col.wwcd"))
    } else {
      parts.push(strings.t("team.participating"))
    }
    if (selectedParticipant && selectedParticipant.qualifier)
      parts.push(selectedParticipant.qualifier)
    return parts.join(" · ")
  }
  readonly property bool currentStageHasScores: Model.hasScoredRows(currentRows)
  readonly property bool hasRowIcons: {
    for (var i = 0; i < currentRows.length; ++i) {
      if (Model.pickIconUrl(currentRows[i], root.isDarkPopup) !== "") return true
    }
    return false
  }
  readonly property bool hasMatchesCol: {
    for (var i = 0; i < currentRows.length; ++i) {
      if (currentRows[i].matches !== null) return true
    }
    return false
  }
  readonly property bool hasWwcdCol: {
    for (var i = 0; i < currentRows.length; ++i) {
      if (currentRows[i].wwcd !== null) return true
    }
    return false
  }
  readonly property bool hasSplitCols: {
    for (var i = 0; i < currentRows.length; ++i) {
      if (currentRows[i].place !== null || currentRows[i].elim !== null) return true
    }
    return false
  }

  readonly property string heroTitle: {
    if (standingsData && standingsData.title) return Model.sanitizePlain(standingsData.title, 72)
    if (selectedTournament && selectedTournament.name) return selectedTournament.name
    return strings.t("title")
  }

  readonly property string heroMeta: {
    var parts = []
    if (isSelectedLive) parts.push(strings.t("phase.ongoing"))
    else if (selectedTournament && selectedTournament.tier) parts.push(selectedTournament.tier + "-Tier")
    if (standingsData && standingsData.location) parts.push(Model.sanitizePlain(standingsData.location, 28))
    if (selectedTournament && selectedTournament.prize) parts.push(selectedTournament.prize)
    else if (standingsData && standingsData.prize) parts.push(Model.sanitizePlain(standingsData.prize, 24))
    if (parts.length < 3 && selectedTournament && selectedTournament.date) parts.push(selectedTournament.date)
    return parts.join(" · ")
  }

  FileView {
    id: followsFile
    path: root.statePath
    watchChanges: true
    atomicWrites: true
    printErrors: false
    onFileChanged: reload()
    onLoaded: {
      root.followedPages = Model.parseFollowsFile(text())
      if (root.followedPages.length > 0 && root.autoRefresh && root.allTournaments.length === 0) {
        root.fetchList(false)
      }
    }
    onLoadFailed: root.followedPages = []
  }

  function toggleFollow(page) {
    var target = page || selectedPage
    if (!Model.isValidWikiPage(target)) return
    var next = Model.toggleFollowPage(followedPages, target)
    followedPages = next
    followsFile.setText(JSON.stringify(next) + "\n")
    if (phaseFilter === "followed") ensureVisibleSelection()
  }

  function open() {
    root.nowMs = Date.now()
    root.controller.show()
    if (allTournaments.length === 0) fetchList(false)
    else if (selectedPage !== "" && !standingsData) fetchStandings(selectedPage, false)
  }

  function openFromHotkey() {
    open()
  }

  function close() {
    root.controller.hide()
  }

  function toggle() {
    if (root.opened) root.close()
    else root.openFromHotkey()
  }

  function switchPanel(direction) {
    if (root.bar && typeof root.bar.switchPanelFrom === "function")
      return root.bar.switchPanelFrom(root.barIdentity, direction)
    return false
  }

  function refresh(force) {
    var f = force === true
    fetchList(f)
    if (Model.isValidWikiPage(selectedPage)) {
      fetchStandings(selectedPage, f)
    }
  }

  function fetchList(force) {
    if (listProc.running) return
    loadingList = true
    errorMessage = ""
    var args = ["python3", scriptPath, "list"]
    if (force) args.push("--force")
    listProc.command = args
    listProc.running = true
  }

  function fetchStandings(page, force) {
    if (!Model.isValidWikiPage(page)) return
    if (standingsProc.running) standingsProc.running = false
    loadingStandings = true
    errorMessage = ""
    var args = ["python3", scriptPath, "standings", page]
    if (force) args.push("--force")
    standingsProc.requestPage = page
    standingsProc.command = args
    standingsProc.running = true
  }

  function selectTournament(page) {
    if (!Model.isValidWikiPage(page)) return
    if (selectedPage === page && standingsData && standingsData.page === page) return
    selectedPage = page
    selectedTeamName = ""
    standingsData = null
    selectedStageIndex = 0
    fetchStandings(page, false)
  }

  function stepTournament(delta) {
    var list = filteredTournaments
    if (!list || list.length === 0) return
    var idx = -1
    for (var i = 0; i < list.length; ++i) {
      if (list[i].page === selectedPage) { idx = i; break }
    }
    if (idx === -1) idx = 0
    else idx = (idx + delta + list.length) % list.length
    selectTournament(list[idx].page)
  }

  function stepStage(delta) {
    if (!stages || stages.length <= 1) return
    selectedStageIndex = (selectedStageIndex + delta + stages.length) % stages.length
  }

  function cyclePhase(delta) {
    var phases = ["all", "followed", "ongoing", "upcoming", "completed"]
    var idx = phases.indexOf(phaseFilter)
    if (idx === -1) idx = 0
    phaseFilter = phases[(idx + delta + phases.length) % phases.length]
    ensureVisibleSelection()
  }

  function ensureVisibleSelection() {
    var list = filteredTournaments
    if (list.length === 0) {
      selectedPage = ""
      standingsData = null
      return
    }
    for (var i = 0; i < list.length; ++i) {
      if (list[i].page === selectedPage) return
    }
    selectTournament(Model.pickDefaultTournamentPage(list, followedPages))
  }

  function openWiki() {
    var target = (inTeamView && selectedTeamWiki !== "") ? selectedTeamWiki : selectedPage
    if (!Model.isValidWikiPage(target)) return
    var url = "https://liquipedia.net/pubgmobile/" + target
    Quickshell.execDetached(["xdg-open", url])
  }

  function updatedLabel() {
    var mins = Model.updatedAgeMinutes(lastFetchedAtSec, nowMs)
    if (mins < 0) return ""
    if (mins === 0) return strings.t("status.updatedJustNow")
    return strings.tn("status.updatedMinutes", mins).arg(Commons.I18n.formatNumber(mins))
  }

  function statusStripeColor(status) {
    if (status === "up") return root.accentColor
    if (status === "down") return root.urgentColor
    if (status === "stay") return root.dimFg
    return "transparent"
  }

  // Only poll in the background while the user is actually following at least one event.
  Timer {
    id: autoRefreshTimer
    interval: root.refreshMinutes * 60000
    repeat: true
    running: root.autoRefresh && root.followedCount > 0
    onTriggered: root.refresh(false)
  }

  Timer {
    id: clockTick
    interval: 60000
    repeat: true
    running: root.opened
    onTriggered: root.nowMs = Date.now()
  }

  Timer {
    id: listWatchdog
    interval: 22000
    running: listProc.running
    onTriggered: {
      if (listProc.running) {
        listProc.running = false
        root.loadingList = false
        if (root.allTournaments.length === 0) root.errorMessage = strings.t("status.error")
      }
    }
  }

  Timer {
    id: standingsWatchdog
    interval: 22000
    running: standingsProc.running
    onTriggered: {
      if (standingsProc.running) {
        standingsProc.running = false
        root.loadingStandings = false
        if (!root.standingsData) root.errorMessage = strings.t("status.error")
      }
    }
  }

  Process {
    id: listProc
    stdout: StdioCollector {
      waitForEnd: true
      onStreamFinished: {
        root.loadingList = false
        root.nowMs = Date.now()
        var raw = String(text || "").trim()
        if (!raw) {
          if (root.allTournaments.length === 0) root.errorMessage = strings.t("status.error")
          return
        }
        try {
          var data = JSON.parse(raw)
          if (Array.isArray(data.tournaments) && (data.ok === true || root.allTournaments.length === 0)) {
            root.allTournaments = data.tournaments
            if (typeof data.fetchedAt === "number") root.lastFetchedAtSec = data.fetchedAt
          }
          if (data.error && root.allTournaments.length === 0) {
            root.errorMessage = Model.sanitizePlain(data.error, 120)
          }
          var vis = root.filteredTournaments
          if (vis.length > 0) {
            var found = false
            for (var i = 0; i < vis.length; ++i) {
              if (vis[i].page === root.selectedPage) { found = true; break }
            }
            if (!found) {
              root.selectTournament(Model.pickDefaultTournamentPage(vis, root.followedPages))
            } else if (!root.standingsData && root.selectedPage !== "") {
              root.fetchStandings(root.selectedPage, false)
            }
          }
        } catch (e) {
          if (root.allTournaments.length === 0) root.errorMessage = strings.t("status.error")
        }
      }
    }
  }

  Process {
    id: standingsProc
    property string requestPage: ""
    stdout: StdioCollector {
      waitForEnd: true
      onStreamFinished: {
        root.loadingStandings = false
        root.nowMs = Date.now()
        if (standingsProc.requestPage !== root.selectedPage) return
        var raw = String(text || "").trim()
        if (!raw) {
          root.errorMessage = strings.t("status.error")
          return
        }
        try {
          var data = JSON.parse(raw)
          var keepExisting = data.ok !== true && root.standingsData && root.standingsData.page === root.selectedPage
          if (!keepExisting) {
            root.standingsData = data
            if (typeof data.fetchedAt === "number") root.lastFetchedAtSec = data.fetchedAt
            root.selectedStageIndex = Model.pickDefaultStageIndex(data.stages, data.defaultStageIndex)
          }
          var hasContent = (root.standingsData && ((root.standingsData.stages && root.standingsData.stages.length > 0)
            || (root.standingsData.participants && root.standingsData.participants.length > 0)))
          if (data.error && !hasContent) {
            root.errorMessage = Model.sanitizePlain(data.error, 120)
          }
        } catch (e) {
          if (!root.standingsData) root.errorMessage = strings.t("status.error")
        }
      }
    }
  }

  ShellIpc {
    target: root.ipcTarget
    function open(): void { root.openFromHotkey() }
    function close(): void { root.close() }
    function show(): void { root.openFromHotkey() }
    function hide(): void { root.close() }
    function toggle(): void { root.toggle() }
    function refresh(): void { root.refresh(true) }
    function select(page: string): void { root.selectTournament(page) }
    function follow(page: string): void { root.toggleFollow(page) }
    function team(name: string): void { root.selectedTeamName = Model.sanitizePlain(name, 48) }
  }

  KeyboardPanel {
    id: panel
    anchorItem: root.anchorItem
    owner: root.barIdentity
    bar: root.bar
    open: root.opened
    centerOnBar: false
    focusTarget: panel.loadedContent
    contentWidth: panel.fittedContentWidth(Style.space(520))
    contentHeight: panel.fittedContentHeight(panel.loadedContentHeight)

    content: PanelKeyCatcher {
      id: keyCatcher
      implicitHeight: rootColumn.implicitHeight
      anchors.fill: parent
      blocked: rootColumn.tournamentDropdownOpen || rootColumn.stageDropdownOpen
      onCloseRequested: {
        if (root.inTeamView) root.selectedTeamName = ""
        else root.close()
      }
      onTabRequested: function(direction) { root.switchPanel(direction) }
      onMoveRequested: function(dx, dy) {
        if (root.inTeamView) {
          if (dx < 0) root.selectedTeamName = ""
          return
        }
        if (dy !== 0) root.stepTournament(dy)
        else if (dx !== 0) root.stepStage(dx)
      }
      onTextKey: function(t, modifiers) {
        var ch = String(t || "").toLowerCase()
        if (ch === "r" && !root.inTeamView) root.refresh(true)
        else if (ch === "o") root.openWiki()
        else if (ch === "s" && !root.inTeamView) root.toggleFollow(root.selectedPage)
        else if (ch === "]" && !root.inTeamView) root.cyclePhase(1)
        else if (ch === "[" && !root.inTeamView) root.cyclePhase(-1)
      }

      Column {
        id: rootColumn
        width: parent.width
        spacing: Style.spacing.lg

        readonly property bool tournamentDropdownOpen: tournamentDropdown.popupOpen
        readonly property bool stageDropdownOpen: stageDropdown.popupOpen

        // ---- Team Brief / Lineup View (when a team is clicked)
        Column {
          visible: root.inTeamView
          width: parent.width
          spacing: Style.spacing.lg

          PanelHero {
            width: parent.width
            title: root.selectedTeamName
            meta: root.teamDetailMeta
            foreground: root.fg
            fontFamily: root.fontFamily
            iconComponent: Component {
              Item {
                width: Style.space(36)
                height: Style.space(36)

                Image {
                  anchors.fill: parent
                  visible: root.selectedTeamIcon !== ""
                  source: root.selectedTeamIcon
                  sourceSize: Qt.size(Style.space(72), Style.space(72))
                  fillMode: Image.PreserveAspectFit
                  asynchronous: true
                  cache: true
                  smooth: true
                }

                PlainText {
                  anchors.centerIn: parent
                  visible: root.selectedTeamIcon === ""
                  text: "\u{F0849}"
                  color: root.fg
                  font.family: root.fontFamily
                  font.pixelSize: Style.font.display
                }
              }
            }
            trailingControl: Component {
              Row {
                spacing: Style.spacing.xs

                PanelActionButton {
                  iconText: "\u{F004D}"
                  tooltipText: Model.sanitizePlain(strings.t("action.back"), 60)
                  foreground: root.fg
                  fontFamily: root.fontFamily
                  onClicked: root.selectedTeamName = ""
                }

                PanelActionButton {
                  visible: root.selectedTeamWiki !== ""
                  iconText: "\u{F03CC}"
                  tooltipText: Model.sanitizePlain(strings.t("action.openTeamWiki"), 60)
                  foreground: root.fg
                  fontFamily: root.fontFamily
                  onClicked: root.openWiki()
                }
              }
            }
          }

          PanelSeparator {
            foreground: root.fg
          }

          PlainText {
            visible: root.selectedTeamRoster.length === 0
            width: parent.width
            wrapMode: Text.WordWrap
            text: strings.t("team.noLineup")
            color: root.dimFg
            font.family: root.fontFamily
            font.pixelSize: Style.font.bodySmall
            font.italic: true
          }

          Column {
            visible: root.selectedTeamRoster.length > 0
            width: parent.width
            spacing: Style.spacing.xs

            PanelSectionHeader {
              text: strings.t("section.lineup") + " · "
                + strings.tn("section.members", root.selectedTeamRoster.length)
                    .arg(Commons.I18n.formatNumber(root.selectedTeamRoster.length))
              foreground: root.fg
              fontFamily: root.fontFamily
            }

            Flickable {
              id: rosterScroll
              width: parent.width
              height: Math.min(Style.space(288), rosterCol.implicitHeight)
              contentWidth: width
              contentHeight: rosterCol.implicitHeight
              clip: true
              boundsBehavior: Flickable.StopAtBounds
              interactive: contentHeight > height

              WheelScroll {
                flickable: rosterScroll
                stepHeight: Style.space(32)
              }

              Column {
                id: rosterCol
                width: parent.width
                spacing: Style.space(3)

                Repeater {
                  model: root.selectedTeamRoster

                  BorderSurface {
                    required property var modelData
                    required property int index
                    readonly property bool isMain: modelData.group === "main"

                    width: rosterCol.width
                    height: Style.space(30)
                    radius: Style.cornerRadius
                    color: index % 2 === 0
                      ? Qt.rgba(root.fg.r, root.fg.g, root.fg.b, 0.03)
                      : "transparent"
                    borderSpec: Border.none()

                    RowLayout {
                      anchors.fill: parent
                      anchors.leftMargin: Style.space(10)
                      anchors.rightMargin: Style.space(10)
                      spacing: Style.space(8)

                      Image {
                        visible: modelData.flag !== ""
                        Layout.preferredWidth: Style.space(18)
                        Layout.preferredHeight: Style.space(14)
                        sourceSize: Qt.size(Style.space(36), Style.space(28))
                        source: root.opened ? modelData.flag : ""
                        fillMode: Image.PreserveAspectFit
                        asynchronous: true
                        cache: true
                        smooth: true
                      }

                      PlainText {
                        Layout.fillWidth: true
                        text: modelData.name
                        elide: Text.ElideRight
                        color: isMain ? root.fg : root.dimFg
                        font.family: root.fontFamily
                        font.pixelSize: Style.font.body
                        font.bold: isMain
                      }

                      PlainText {
                        visible: modelData.country !== ""
                        text: modelData.country
                        color: root.dimFg
                        font.family: root.fontFamily
                        font.pixelSize: Style.font.caption
                      }

                      BorderSurface {
                        implicitWidth: roleLbl.implicitWidth + Style.space(10)
                        implicitHeight: roleLbl.implicitHeight + Style.space(4)
                        radius: Style.cornerRadius
                        color: isMain
                          ? Style.selectedFillFor(root.fg, root.accentColor)
                          : Qt.rgba(root.fg.r, root.fg.g, root.fg.b, 0.06)
                        borderSpec: Border.none()

                        PlainText {
                          id: roleLbl
                          anchors.centerIn: parent
                          text: modelData.role
                          color: isMain
                            ? Style.selectedStateColor(root.fg, root.accentColor)
                            : root.dimFg
                          font.family: root.fontFamily
                          font.pixelSize: Style.font.caption
                          font.bold: isMain
                        }
                      }
                    }
                  }
                }
              }
            }
          }

          PanelSeparator {
            foreground: root.fg
          }

          RowLayout {
            width: parent.width

            PlainText {
              text: root.heroTitle
              elide: Text.ElideRight
              color: root.dimFg
              font.family: root.fontFamily
              font.pixelSize: Style.font.caption
              Layout.fillWidth: true
            }

            PlainText {
              text: strings.t("source.liquipedia")
              color: root.dimFg
              font.family: root.fontFamily
              font.pixelSize: Style.font.caption
            }
          }
        }

        // ---- Tournament Overview & Standings View
        Column {
          visible: !root.inTeamView
          width: parent.width
          spacing: Style.spacing.lg

        // ---- 1. Native Hero Header
        PanelHero {
          width: parent.width
          title: root.heroTitle
          meta: root.heroMeta
          foreground: root.fg
          fontFamily: root.fontFamily
          iconComponent: Component {
            PlainText {
              text: "\u{F0538}"
              color: root.isSelectedFollowed ? root.accentColor : root.fg
              font.family: root.fontFamily
              font.pixelSize: Style.font.display
            }
          }
          trailingControl: Component {
            Row {
              spacing: Style.spacing.xs

              PanelActionButton {
                iconText: root.isSelectedFollowed ? "\u{F04CE}" : "\u{F04D2}"
                tooltipText: Model.sanitizePlain(
                  root.isSelectedFollowed ? strings.t("action.unfollow") : strings.t("action.follow"), 60
                )
                foreground: root.isSelectedFollowed ? root.accentColor : root.fg
                hoverColor: root.accentColor
                fontFamily: root.fontFamily
                enabled: Model.isValidWikiPage(root.selectedPage)
                onClicked: root.toggleFollow(root.selectedPage)
              }

              PanelActionButton {
                iconText: "\u{F03CC}"
                tooltipText: Model.sanitizePlain(strings.t("action.openWiki"), 60)
                foreground: root.fg
                fontFamily: root.fontFamily
                enabled: Model.isValidWikiPage(root.selectedPage)
                onClicked: root.openWiki()
              }

              PanelActionButton {
                iconText: "\u{F0450}"
                tooltipText: Model.sanitizePlain(strings.t("action.refresh"), 60)
                foreground: root.fg
                fontFamily: root.fontFamily
                enabled: !root.loadingList && !root.loadingStandings
                onClicked: root.refresh(true)
              }
            }
          }
        }

        // ---- 2. Phase Filter & Tournament/Stage Pickers
        Column {
          width: parent.width
          spacing: Style.spacing.sm

          RowLayout {
            width: parent.width
            spacing: Style.spacing.md

            ButtonGroup {
              id: phaseGroup
              focusable: false
              foreground: root.fg
              background: Commons.Color.popups.background
              accent: root.accentColor
              fontFamily: root.fontFamily
              fontSize: Style.font.caption
              value: root.phaseFilter
              options: [
                { value: "all", label: strings.t("phase.all") },
                { value: "followed", label: strings.t("phase.followed") },
                { value: "ongoing", label: strings.t("phase.ongoing") },
                { value: "upcoming", label: strings.t("phase.upcoming") },
                { value: "completed", label: strings.t("phase.completed") }
              ]
              onChanged: function(v) {
                root.phaseFilter = v
                root.ensureVisibleSelection()
              }
            }

            Item { Layout.fillWidth: true }

            PlainText {
              visible: root.followedCount > 0
              text: strings.t("starred.count").arg(Commons.I18n.formatNumber(root.followedCount))
              color: root.dimFg
              font.family: root.fontFamily
              font.pixelSize: Style.font.caption
            }
          }

          Row {
            visible: root.tournamentOptions.length > 0
            width: parent.width
            spacing: Style.spacing.md

            Dropdown {
              id: tournamentDropdown
              showLabel: false
              width: root.stages.length > 1
                ? Math.round((parent.width - Style.spacing.md) * 0.62)
                : parent.width
              foreground: root.fg
              background: Commons.Color.popups.background
              popupBorder: Commons.Color.popups.border
              accent: root.accentColor
              fontFamily: root.fontFamily
              options: root.tournamentOptions
              value: root.selectedPage
              onChanged: function(v) { root.selectTournament(v) }
            }

            Dropdown {
              id: stageDropdown
              visible: root.stages.length > 1
              showLabel: false
              width: parent.width - tournamentDropdown.width - Style.spacing.md
              foreground: root.fg
              background: Commons.Color.popups.background
              popupBorder: Commons.Color.popups.border
              accent: root.accentColor
              fontFamily: root.fontFamily
              options: root.stageOptions
              value: String(root.selectedStageIndex)
              onChanged: function(v) {
                var idx = parseInt(v, 10)
                if (!isNaN(idx) && idx >= 0 && idx < root.stages.length) {
                  root.selectedStageIndex = idx
                }
              }
            }
          }
        }

        PanelSeparator {
          foreground: root.fg
        }

        // ---- 3. Loading / Empty / TBD States
        PlainText {
          visible: (root.loadingList && root.allTournaments.length === 0) || root.loadingStandings
          width: parent.width
          text: strings.t("status.loading")
          color: root.dimFg
          font.family: root.fontFamily
          font.pixelSize: Style.font.bodySmall
          font.italic: true
        }

        PlainText {
          visible: !root.loadingList && root.filteredTournaments.length === 0
          width: parent.width
          wrapMode: Text.WordWrap
          text: root.errorMessage !== ""
            ? root.errorMessage
            : (root.phaseFilter === "followed" ? strings.t("status.emptyFollowed") : strings.t("status.emptyPhase"))
          color: root.dimFg
          font.family: root.fontFamily
          font.pixelSize: Style.font.bodySmall
        }

        PlainText {
          visible: !root.loadingStandings && root.selectedPage !== "" && root.filteredTournaments.length > 0
            && !root.currentStageHasScores && root.currentParticipants.length === 0
          width: parent.width
          wrapMode: Text.WordWrap
          text: root.errorMessage !== "" ? root.errorMessage : strings.t("status.tbd")
          color: root.dimFg
          font.family: root.fontFamily
          font.pixelSize: Style.font.bodySmall
          font.italic: true
        }

        // ---- 3b. Participating Teams Grid (while awaiting first scores)
        Column {
          visible: !root.loadingStandings && root.selectedPage !== "" && root.filteredTournaments.length > 0
            && !root.currentStageHasScores && root.currentParticipants.length > 0
          width: parent.width
          spacing: Style.spacing.xs

          RowLayout {
            width: parent.width
            spacing: Style.space(6)

            PanelSectionHeader {
              text: strings.t("section.participants") + " · "
                + strings.tn("section.teams", root.currentParticipants.length)
                    .arg(Commons.I18n.formatNumber(root.currentParticipants.length))
              foreground: root.fg
              fontFamily: root.fontFamily
              Layout.fillWidth: true
            }

            PlainText {
              text: strings.t("section.awaitingScores")
              color: root.dimFg
              font.family: root.fontFamily
              font.pixelSize: Style.font.caption
              font.bold: true
            }
          }

          Flickable {
            id: participantsScroll
            width: parent.width
            height: Math.min(Style.space(254), participantsGrid.implicitHeight)
            contentWidth: width
            contentHeight: participantsGrid.implicitHeight
            clip: true
            boundsBehavior: Flickable.StopAtBounds
            interactive: contentHeight > height

            WheelScroll {
              flickable: participantsScroll
              stepHeight: Style.space(32)
            }

            Grid {
              id: participantsGrid
              width: parent.width
              columns: 2
              columnSpacing: Style.spacing.sm
              rowSpacing: Style.spacing.xs

              Repeater {
                model: root.currentParticipants

                BorderSurface {
                  required property var modelData
                  required property int index
                  readonly property string iconUrl: root.opened
                    ? Model.pickIconUrl(modelData, root.isDarkPopup) : ""

                  width: Math.floor((participantsGrid.width - Style.spacing.sm) / 2)
                  height: Style.space(28)
                  radius: Style.cornerRadius
                  color: pHover.hovered
                    ? Style.hoverFillFor(root.fg, root.accentColor)
                    : Qt.rgba(root.fg.r, root.fg.g, root.fg.b, 0.03)
                  borderSpec: Border.none()

                  HoverHandler { id: pHover }

                  MouseArea {
                    anchors.fill: parent
                    cursorShape: Qt.PointingHandCursor
                    onClicked: root.selectedTeamName = modelData.team
                  }

                  RowLayout {
                    anchors.fill: parent
                    anchors.leftMargin: Style.space(8)
                    anchors.rightMargin: Style.space(8)
                    spacing: Style.space(7)

                    Image {
                      visible: iconUrl !== ""
                      Layout.preferredWidth: Style.space(18)
                      Layout.preferredHeight: Style.space(18)
                      sourceSize: Qt.size(Style.space(36), Style.space(36))
                      source: iconUrl
                      fillMode: Image.PreserveAspectFit
                      asynchronous: true
                      cache: true
                      smooth: true
                    }

                    PlainText {
                      Layout.fillWidth: true
                      text: modelData.team
                      elide: Text.ElideRight
                      color: root.fg
                      font.family: root.fontFamily
                      font.pixelSize: Style.font.bodySmall
                    }
                  }
                }
              }
            }
          }
        }

        // ---- 4. Points Table Header + Rows
        Column {
          visible: root.currentRows.length > 0 && root.currentStageHasScores
          width: parent.width
          spacing: Style.spacing.xs

          RowLayout {
            width: parent.width
            spacing: Style.space(6)

            PanelSectionHeader {
              text: root.currentStage
                ? (Model.stageOptionLabel(root.currentStage, root.selectedStageIndex).toUpperCase()
                   + " · " + strings.tn("section.teams", root.currentRows.length).arg(Commons.I18n.formatNumber(root.currentRows.length)))
                : strings.t("section.standings")
              foreground: root.fg
              fontFamily: root.fontFamily
              Layout.fillWidth: true
              elide: Text.ElideRight
            }

            Row {
              spacing: Style.space(4)
              Layout.rightMargin: Style.space(8)

              PlainText {
                visible: root.hasMatchesCol
                width: Style.space(30)
                text: strings.t("col.mp")
                color: root.dimFg
                font.family: root.fontFamily
                font.pixelSize: Style.font.caption
                font.bold: true
                horizontalAlignment: Text.AlignRight
              }
              PlainText {
                visible: root.hasWwcdCol
                width: Style.space(38)
                text: strings.t("col.wwcd")
                color: root.dimFg
                font.family: root.fontFamily
                font.pixelSize: Style.font.caption
                font.bold: true
                horizontalAlignment: Text.AlignRight
              }
              PlainText {
                visible: root.hasSplitCols
                width: Style.space(36)
                text: strings.t("col.place")
                color: root.dimFg
                font.family: root.fontFamily
                font.pixelSize: Style.font.caption
                font.bold: true
                horizontalAlignment: Text.AlignRight
              }
              PlainText {
                visible: root.hasSplitCols
                width: Style.space(36)
                text: strings.t("col.elim")
                color: root.dimFg
                font.family: root.fontFamily
                font.pixelSize: Style.font.caption
                font.bold: true
                horizontalAlignment: Text.AlignRight
              }
              PlainText {
                width: Style.space(42)
                text: strings.t("col.pts")
                color: root.fg
                font.family: root.fontFamily
                font.pixelSize: Style.font.caption
                font.bold: true
                horizontalAlignment: Text.AlignRight
              }
            }
          }

          Flickable {
            id: tableScroll
            width: parent.width
            height: Math.min(Style.space(298), rowsCol.implicitHeight)
            contentWidth: width
            contentHeight: rowsCol.implicitHeight
            clip: true
            boundsBehavior: Flickable.StopAtBounds
            interactive: contentHeight > height

            WheelScroll {
              flickable: tableScroll
              stepHeight: Style.space(30)
            }

            Column {
              id: rowsCol
              width: parent.width
              spacing: Style.space(2)

              Repeater {
                model: root.currentRows

                BorderSurface {
                  required property var modelData
                  required property int index
                  readonly property bool isFirst: modelData.rank === 1
                  readonly property bool isTopThree: modelData.rank <= 3

                  width: rowsCol.width
                  height: Style.space(28)
                  radius: Style.cornerRadius
                  color: isFirst
                    ? Style.selectedFillFor(root.fg, root.accentColor)
                    : (rowHover.hovered
                        ? Style.hoverFillFor(root.fg, root.accentColor)
                        : (index % 2 === 0 ? Qt.rgba(root.fg.r, root.fg.g, root.fg.b, 0.03) : "transparent"))
                  borderSpec: isFirst
                    ? Border.controlSpec("selected", root.fg, root.accentColor)
                    : Border.none()

                  HoverHandler { id: rowHover }

                  MouseArea {
                    anchors.fill: parent
                    cursorShape: modelData.team !== "TBD" ? Qt.PointingHandCursor : Qt.ArrowCursor
                    enabled: modelData.team !== "TBD"
                    onClicked: root.selectedTeamName = modelData.team
                  }

                  Rectangle {
                    visible: modelData.status !== "" && !isFirst
                    anchors.left: parent.left
                    anchors.top: parent.top
                    anchors.bottom: parent.bottom
                    anchors.topMargin: Style.space(5)
                    anchors.bottomMargin: Style.space(5)
                    width: Style.space(2)
                    radius: Style.cornerRadius > 0 ? width / 2 : 0
                    color: root.statusStripeColor(modelData.status)
                  }

                  RowLayout {
                    anchors.fill: parent
                    anchors.leftMargin: Style.space(8)
                    anchors.rightMargin: Style.space(8)
                    spacing: Style.space(6)

                    PlainText {
                      Layout.preferredWidth: Style.space(22)
                      text: Model.formatStat(modelData.rank, Commons.I18n.formatNumber)
                      color: isFirst
                        ? Style.selectedStateColor(root.fg, root.accentColor)
                        : (isTopThree ? root.fg : root.dimFg)
                      font.family: root.fontFamily
                      font.pixelSize: Style.font.bodySmall
                      font.bold: isTopThree
                      horizontalAlignment: Text.AlignHCenter
                    }

                    RowLayout {
                      Layout.fillWidth: true
                      spacing: Style.space(6)

                      Image {
                        readonly property string rowIcon: root.opened
                          ? Model.pickIconUrl(modelData, root.isDarkPopup) : ""
                        visible: root.hasRowIcons
                        Layout.preferredWidth: Style.space(16)
                        Layout.preferredHeight: Style.space(16)
                        sourceSize: Qt.size(Style.space(32), Style.space(32))
                        source: rowIcon
                        fillMode: Image.PreserveAspectFit
                        asynchronous: true
                        cache: true
                        smooth: true
                      }

                      PlainText {
                        Layout.maximumWidth: parent.width - (tagLabel.visible ? tagLabel.implicitWidth + Style.space(6) : 0) - (root.hasRowIcons ? Style.space(22) : 0)
                        text: modelData.team
                        elide: Text.ElideRight
                        color: isFirst ? Style.selectedStateColor(root.fg, root.accentColor) : root.fg
                        font.family: root.fontFamily
                        font.pixelSize: Style.font.bodySmall
                        font.bold: isTopThree
                      }

                      PlainText {
                        id: tagLabel
                        visible: modelData.tag !== ""
                          && modelData.team.toLowerCase().indexOf(modelData.tag.toLowerCase()) === -1
                        text: modelData.tag
                        color: root.dimFg
                        font.family: root.fontFamily
                        font.pixelSize: Style.font.caption
                      }

                      Item { Layout.fillWidth: true }
                    }

                    Row {
                      spacing: Style.space(4)

                      PlainText {
                        visible: root.hasMatchesCol
                        width: Style.space(30)
                        text: Model.formatStat(modelData.matches, Commons.I18n.formatNumber)
                        color: root.dimFg
                        font.family: root.fontFamily
                        font.pixelSize: Style.font.bodySmall
                        horizontalAlignment: Text.AlignRight
                      }
                      PlainText {
                        visible: root.hasWwcdCol
                        width: Style.space(38)
                        text: Model.formatStat(modelData.wwcd, Commons.I18n.formatNumber)
                        color: (modelData.wwcd !== null && modelData.wwcd > 0) ? root.accentColor : root.dimFg
                        font.family: root.fontFamily
                        font.pixelSize: Style.font.bodySmall
                        font.bold: modelData.wwcd !== null && modelData.wwcd > 0
                        horizontalAlignment: Text.AlignRight
                      }
                      PlainText {
                        visible: root.hasSplitCols
                        width: Style.space(36)
                        text: Model.formatStat(modelData.place, Commons.I18n.formatNumber)
                        color: root.dimFg
                        font.family: root.fontFamily
                        font.pixelSize: Style.font.bodySmall
                        horizontalAlignment: Text.AlignRight
                      }
                      PlainText {
                        visible: root.hasSplitCols
                        width: Style.space(36)
                        text: Model.formatStat(modelData.elim, Commons.I18n.formatNumber)
                        color: root.dimFg
                        font.family: root.fontFamily
                        font.pixelSize: Style.font.bodySmall
                        horizontalAlignment: Text.AlignRight
                      }
                      PlainText {
                        width: Style.space(42)
                        text: Model.formatStat(modelData.total, Commons.I18n.formatNumber)
                        color: isFirst
                          ? Style.selectedStateColor(root.fg, root.accentColor)
                          : root.fg
                        font.family: root.fontFamily
                        font.pixelSize: Style.font.bodySmall
                        font.bold: true
                        horizontalAlignment: Text.AlignRight
                      }
                    }
                  }
                }
              }
            }
          }
        }

        // ---- 5. Minimal Footer
        PanelSeparator {
          foreground: root.fg
        }

        RowLayout {
          width: parent.width

          PlainText {
            text: {
              var upd = root.updatedLabel()
              return upd
                ? (strings.t("source.liquipedia") + " · " + upd)
                : strings.t("source.liquipedia")
            }
            color: root.dimFg
            font.family: root.fontFamily
            font.pixelSize: Style.font.caption
            Layout.fillWidth: true
          }

            PlainText {
              text: root.autoRefresh && root.followedCount > 0
                ? strings.t("status.autoOn").arg(Commons.I18n.formatNumber(root.refreshMinutes))
                : strings.t("status.autoOff")
              color: root.dimFg
              font.family: root.fontFamily
              font.pixelSize: Style.font.caption
            }
          }
        }
      }
    }
  }
}
