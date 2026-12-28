// Copyright (C) 2026 SAKIΞ (https://sakie.me)
// SPDX-License-Identifier: GPL-3.0-only
// Additional terms (credits, name of modified versions): see NOTICE

import QtQuick
import QtQuick.Window
import "icons.js" as Icons

// Order and draw what the "apps" bridge (saki_search.py) returns.
Window {
    id: win
    flags: Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint
    color: "#99050505"
    visibility: Window.Hidden
    title: "Saki Search"

    // Translate a text with langs/*.json and fill its {blanks}.
    function tr(text, values) {
        return (texts[text] || text).replace(/\{(\w+)\}/g, (all, name) => values && name in values ? values[name] : all)
    }

    // Read again each time the window opens.
    readonly property var theme: apps.theme
    readonly property color bg: theme.bg
    readonly property color text: theme.text
    readonly property color label: theme.label
    readonly property color secondary: theme.secondary
    readonly property color line: theme.line
    readonly property color accent: theme.accent
    // First installed one, else the system's fixed-width font.
    readonly property string mono: ["JetBrainsMono Nerd Font Mono", "JetBrains Mono"]
        .find(f => Qt.fontFamilies().indexOf(f) >= 0) || "monospace"
    // 1 = full size; small labels never go under px(…, 11).
    readonly property real zoom: 0.8
    function px(n, min) { return Math.max(Math.round(n * zoom), min || 0) }
    // True without a file index yet (first start).
    property bool reading: false
    onVisibleChanged: reading = visible && apps.reading_files()
    Timer {
        interval: 500; repeat: true; running: win.visible && win.reading
        onTriggered: if (!apps.reading_files()) { win.reading = false; merge.restart() }
    }
    property bool clipMode: false   // browsing the clipboard history

    function open() {
        apps.reload()
        clipMode = false
        box.builtFor = "\u0000"
        input.text = ""
        merge.restart()
        win.showFullScreen()
        win.raise()
        win.requestActivate()
        input.forceActiveFocus()
    }
    function openWith(t) { open(); input.text = t; input.cursorPosition = t.length }
    function close() { win.hide(); input.text = "" }
    function toggle() { win.visible ? close() : open() }

    onActiveChanged: if (!active && visible) close()

    MouseArea { anchors.fill: parent; onClicked: win.close() }

    Rectangle {
        id: box
        width: win.px(860)
        anchors.horizontalCenter: parent.horizontalCenter
        y: parent.height * 0.18
        height: Math.min(header.height + Math.max(list.contentHeight, box.nothing ? win.px(40) : 0) + win.px(30) + win.px(10) + win.px(30)
                         + (hints.visible ? hints.height + win.px(14) : 0), parent.height * 0.7)
        color: win.bg
        border.color: win.line
        MouseArea { anchors.fill: parent }

        Column {
            id: header
            anchors { left: parent.left; right: parent.right; top: parent.top; margins: win.px(30) }
            spacing: win.px(14)
            Row {
                spacing: win.px(16)
                Text { text: "›"; color: win.accent; font.family: win.mono; font.pixelSize: win.px(29); anchors.verticalCenter: parent.verticalCenter }
                TextInput {
                    id: input
                    width: box.width - win.px(110)
                    color: win.text
                    font.family: win.mono; font.pixelSize: win.px(26)
                    selectionColor: win.theme.selection; selectedTextColor: win.text
                    cursorDelegate: Rectangle { width: 2; color: win.accent; visible: input.cursorVisible }
                    anchors.verticalCenter: parent.verticalCenter
                    Text {
                        width: input.width
                        elide: Text.ElideRight
                        text: win.clipMode ? win.tr("Search the clipboard…") : win.tr("App, file, window, setting…")
                        visible: !input.text
                        color: win.theme.placeholder; font: input.font
                    }
                    Keys.onEscapePressed: win.close()
                    // Close on Backspace in an empty field, except on key repeat (held to erase).
                    Keys.onPressed: (ev) => { if ((ev.modifiers & Qt.ControlModifier) && (ev.key === Qt.Key_W || ev.key === Qt.Key_Q)) { list.closeCurrent(ev.key === Qt.Key_Q); ev.accepted = true; return }
                                              if ((ev.modifiers & Qt.ControlModifier) && ev.key === Qt.Key_Comma) { apps.launch("saki-search-settings.desktop"); win.close(); ev.accepted = true; return }
                                              if (ev.key === Qt.Key_Backspace && !ev.isAutoRepeat && input.text.length === 0) { win.close(); ev.accepted = true } }
                    // Ctrl+W closes the selected window, Ctrl+Q quits its app; the search stays open.
                    Keys.onShortcutOverride: (ev) => { if ((ev.modifiers & Qt.ControlModifier) && (ev.key === Qt.Key_W || ev.key === Qt.Key_Q)) ev.accepted = true }
                    Keys.onDownPressed: list.incrementCurrentIndex()
                    Keys.onUpPressed: list.decrementCurrentIndex()
                    Keys.onTabPressed: list.incrementCurrentIndex()
                    // Shift+Enter shows a file in its folder.
                    Keys.onReturnPressed: (ev) => box.enter(ev.modifiers & Qt.ShiftModifier)
                    Keys.onEnterPressed: (ev) => box.enter(ev.modifiers & Qt.ShiftModifier)
                }
            }
            Rectangle { width: parent.width; height: 1; color: input.text ? win.accent : win.line }
        }

        property var slow: ({})        // rows of the slow sources, from apps.look()
        property var pending: null     // Enter pressed before the results: { reveal }
        property int stayAt: -1        // row to select again after "See more"
        readonly property bool ready: builtFor === input.text.trim()
        readonly property bool nothing: ready && builtFor !== "" && merged.count === 0 && !win.reading
        readonly property var kindIcons: ({ image: "image-x-generic", video: "video-x-generic", audio: "audio-x-generic",
                                            document: "x-office-document", archive: "package-x-generic" })

        ListModel { id: merged }
        Timer { id: merge; interval: 40; onTriggered: box.refresh() }
        // Apps and windows do not wait for a slow disk.
        Timer { id: early; interval: 80; onTriggered: if (win.visible && box.knownNow(input.text.trim())) { box.slow = {}; box.rebuild() } }
        Connections { target: input; function onTextChanged() { box.pending = null; box.stayAt = -1; early.stop(); merge.restart() } }
        Connections {
            target: apps
            function onFound(query, rows) {
                if (!win.visible || win.clipMode || query !== input.text.trim()) return
                early.stop()
                box.slow = rows
                box.rebuild()
            }
            function onReloaded() {
                if (win.visible && !win.clipMode && box.ready) box.rebuild()
            }
        }
        // The list keeps the previous rows until the new ones are there.
        function refresh() {
            const q = input.text.trim()
            if (q && !win.clipMode && !box.isMath(q, apps.answers(q))) {
                apps.look(q)
                if (!box.ready) early.restart()
                return
            }
            box.slow = {}
            box.rebuild()
        }
        // Tell whether an app or a window matches as typed: the first row will not change.
        function knownNow(q) {
            return (apps.enabled("apps") && apps.search(q).some(a => !a.fixed && !a.inner)) || apps.windows_matching(q).length > 0
        }
        // Run the selected row, once the list matches the text.
        function enter(reveal) {
            if (box.ready) list.runCurrent(reveal)
            else box.pending = { reveal: reveal }
        }
        // "12*" counts too; a date ("2026-12-15") does not.
        function isMath(q, answered) {
            return answered.length ? answered[0].kind === "calc" : /^[\d\s.,+\-*\/^%()=]+$/.test(q) && /[+*^%(]/.test(q)
        }

        function add(o) { merged.append(Object.assign({ group: "", lead: false, program: false }, o)) }
        // Group the windows by app, its name in a left column on the first one.
        function windowRows(list) {
            let prev = null
            const out = []
            for (const w of list) {
                out.push({ kind: "window", ref: w.id, section: win.tr("Windows"), display: w.title, subtext: "", icon: w.icon,
                           group: w.app, lead: w.app !== prev })
                prev = w.app
            }
            return out
        }
        // Return the site of an address: "https://www.youtube.com/watch?v=…" -> "youtube.com".
        function host(url) {
            const m = String(url).match(/^[a-z]+:\/\/(?:www\.)?([^\/?#]+)/i)
            return m ? m[1] : String(url)
        }
        // Remove accents, case and punctuation.
        function plain(t) {
            return String(t).normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase()
                .replace(/[^a-z0-9]+/g, " ").trim()
        }
        // Show the typed words in accent colour, case-insensitive and HTML-safe.
        function lit(text) {
            let t = String(text).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
            const accents = { a: "aàâä", e: "eéèêë", i: "iîï", o: "oôö", u: "uùûü", c: "cç" }
            const words = input.text.trim().split(/\s+/).filter(w => w.length >= 2).map(w => {
                w = w.normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase()
                if (w.length > 3 && w.endsWith("s")) w = w.slice(0, -1)
                return w.replace(/[.*+?^${}()|[\]\\]/g, "\\$&").replace(/&/g, "&amp;")
                        .replace(/[aeiouc]/g, ch => "[" + accents[ch] + "]")
            })
            if (!words.length) return t
            return t.replace(new RegExp("((?:" + words.join("|") + ")s?)", "gi"), '<font color="' + win.accent + '">$1</font>')
        }

        function restore(keep) {
            let at = 0
            if (box.stayAt >= 0) at = Math.min(box.stayAt, merged.count - 1)
            else if (keep) for (let i = 0; i < merged.count; i++) {
                const o = merged.get(i)
                if (o.kind + "\u0001" + o.ref === keep) { at = i; break }
            }
            list.currentIndex = at
            if (box.stayAt >= 0) list.positionViewAtIndex(at, ListView.Contain)
            box.stayAt = -1
            const enter = box.pending
            box.pending = null
            if (enter) list.runCurrent(enter.reveal)
        }
        property string builtFor: "\u0000"   // text of the last rebuild
        // Order: picked before for this text, matches as typed, then guesses labelled "Read as …".
        function rebuild() {
            const q = input.text.trim()
            const cur = q === box.builtFor && list.currentIndex > 0 && list.currentIndex < merged.count
                      ? merged.get(list.currentIndex) : null
            const keep = cur ? cur.kind + "\u0001" + cur.ref : ""
            box.builtFor = q
            merged.clear()
            if (win.clipMode) {
                for (const c of apps.clipboard(q))
                    box.add({ kind: "clip", ref: c.full, section: win.tr("Clipboard"), display: c.text, subtext: "", icon: "edit-paste" })
                box.restore(keep)
                return
            }
            if (!q) {
                for (const o of box.windowRows(apps.windows())) box.add(o)
                for (const a of apps.actions(""))
                    box.add({ kind: "action", ref: a.id, section: win.tr("Actions"), display: a.label, subtext: "", icon: a.icon })
                box.restore(keep)
                return
            }
            const appRows = apps.enabled("apps") ? apps.search(q) : []
            const answered = apps.answers(q)
            const isMath = box.isMath(q, answered)
            const places = box.slow.places || []
            const appRow = a => ({ kind: "app", ref: a.id, section: win.tr("Applications"), display: a.name, subtext: a.generic, icon: a.icon })
            const placeRow = p => ({ kind: "place", ref: p.path, section: p.section, display: p.name, subtext: p.where,
                                     program: p.program, icon: p.dir ? "folder" : (box.kindIcons[p.kind] || "text-x-generic") })
            const setRows = isMath ? [] : apps.settings_search(q)
            const setRow = r => ({ kind: "setting", ref: r.id, section: win.tr("Settings"), display: r.name, subtext: r.desc, icon: r.icon })
            const picked = []
            for (const r of setRows) { const w = apps.learned(q, "setting:" + r.id); if (w > 0) picked.push([w, setRow(r)]) }
            for (const a of appRows) { const w = apps.learned(q, "app:" + a.id); if (w > 0) picked.push([w, appRow(a)]) }
            for (const p of places) { const w = apps.learned(q, "file:" + p.path); if (w > 0) picked.push([w, placeRow(p)]) }
            picked.sort((x, y) => y[0] - x[0])
            const taken = new Set(picked.map(t => t[1].kind + t[1].ref))
            for (const t of picked) box.add(Object.assign(t[1], { section: win.tr("Picked before") }))
            const fresh = o => !taken.has(o.kind + o.ref)
            const guessed = []
            const insideWords = []

            const exact = []
            for (const o of answered)
                exact.push({ kind: o.kind, ref: o.ref, section: o.kind === "calc" ? win.tr("Calculator") : win.tr("Date and time"),
                             display: o.display, subtext: o.subtext, icon: "" })
            for (const o of box.windowRows(apps.windows_matching(q))) exact.push(o)
            for (const a of appRows.filter(a => fresh(appRow(a)))) {
                if (a.fixed) guessed.push(Object.assign(appRow(a), { section: win.tr("Read as “{words}”: apps", { words: a.fixed }) }))
                else if (a.inner) insideWords.push(appRow(a))
                else exact.push(appRow(a))
            }
            const acts = apps.actions(q)
            for (const a of acts.filter(a => a.strong))
                exact.push({ kind: "action", ref: a.id, section: win.tr("Actions"), display: a.label, subtext: "", icon: a.icon })
            const pages = setRows.filter(r => fresh(setRow(r)))
            for (const r of pages.filter(r => r.front)) exact.push(setRow(r))
            const web = []
            if (!isMath) {
                const tabRows = box.slow.tabs || []
                const seenUrls = tabRows.map(t => t.url)
                for (const t of tabRows)
                    web.push({ kind: "tab", ref: t.url, title: t.title, section: win.tr("Open tabs"), display: t.title,
                               subtext: box.host(t.url), icon: t.icon })
                for (const t of box.slow.bookmarks || [])
                    web.push({ kind: "bookmark", ref: t.url, section: win.tr("Bookmarks"), display: t.title, subtext: box.host(t.url), icon: "" })
                for (const t of (box.slow.history || []).filter(t => seenUrls.indexOf(t.url) < 0))
                    web.push({ kind: "visit", ref: t.url, section: win.tr("History"), display: t.title,
                               subtext: box.host(t.url), icon: t.icon })
            }
            if (!isMath)
                for (const c of box.slow.content || []) {
                    const o = { kind: "place", ref: c.path, section: win.tr("Inside files"), display: c.name,
                                subtext: "…" + c.snippet + "…", icon: "x-office-document" }
                    if (fresh(o) && !places.some(p => p.path === c.path)) web.push(o)
                }
            let webAdded = false
            const shownPlaces = places.filter(p => fresh(placeRow(p)))
            shownPlaces.forEach((p, i) => {
                if (p.guess) { guessed.push(placeRow(p)); return }
                if (!webAdded && p.program) { for (const o of web) exact.push(o); webAdded = true }
                exact.push(placeRow(p))
                const next = shownPlaces[i + 1]
                if (p.more > 0 && (!next || next.section !== p.section)) {
                    const step = Math.min(40, p.more)
                    exact.push({ kind: "more", ref: p.program ? "prog" : "mine",
                                 section: p.section, subtext: "", icon: "",
                                 display: p.left === 1 ? win.tr("See the other one")
                                        : p.left <= step ? win.tr("See the {n} others", { n: p.left }) : win.tr("See {n} more", { n: step }) })
                }
            })
            if (!webAdded) for (const o of web) exact.push(o)
            for (const a of acts.filter(a => !a.strong))
                exact.push({ kind: "action", ref: a.id, section: win.tr("Actions"), display: a.label, subtext: "", icon: a.icon })
            const byKeyword = []
            for (const r of pages.filter(r => !r.front)) {
                if (r.strong) exact.push(setRow(r)); else byKeyword.push(setRow(r))
            }
            const nq = box.plain(q)
            const same = o => o.kind !== "window" && o.kind !== "calc" && o.kind !== "date" && box.plain(o.display) === nq
                              && !o.program
            const first = o => o.kind === "app" || o.kind === "setting" || o.kind === "action"
            // filter() keeps the order; QML's sort() is not guaranteed stable.
            const top = exact.filter(o => same(o) && first(o)).concat(exact.filter(o => same(o) && !first(o)))
            for (const o of top) box.add(o)
            for (const o of exact.filter(o => !same(o))) box.add(o)
            for (const o of insideWords) box.add(o)
            for (const o of byKeyword) box.add(o)
            for (const o of guessed) box.add(o)
            box.restore(keep)
        }

        ListView {
            id: list
            anchors { left: parent.left; right: parent.right; top: header.bottom; bottom: hints.visible ? hints.top : parent.bottom
                      margins: win.px(30); topMargin: win.px(10); bottomMargin: hints.visible ? win.px(14) : win.px(30) }
            clip: true
            currentIndex: 0
            highlightMoveDuration: 0
            keyNavigationWraps: true
            model: merged
            // Close the selected window, or all those of the selected app.
            function closeCurrent(quitApp) {
                if (count === 0) return
                const it = merged.get(currentIndex)
                if (it.kind === "window") apps.close_windows(it.ref, false, "", quitApp)
                else if (it.kind === "app") apps.close_windows("", true, it.ref, quitApp)
                else return
                refreshSoon.restart()
            }
            // Windows need a moment to close, or to ask to save.
            Timer { id: refreshSoon; interval: 350; onTriggered: { if (!box.ready) return; const i = list.currentIndex; box.rebuild(); list.currentIndex = Math.min(i, list.count - 1) } }
            function runCurrent(reveal) {
                if (count === 0) return
                const it = merged.get(currentIndex)
                if (it.kind === "app") { apps.remember(input.text, "app:" + it.ref); apps.launch(it.ref); win.close(); return }
                if (it.kind === "place") { apps.remember(input.text, "file:" + it.ref); apps.open_place(it.ref, !!reveal); win.close(); return }
                if (it.kind === "window") { apps.activate_window(it.ref); win.close(); return }
                if (it.kind === "more") {
                    box.stayAt = currentIndex
                    apps.places_more(input.text.trim(), it.ref)
                    apps.look(input.text.trim())
                    return
                }
                if (it.kind === "clip") { apps.copy_clip(it.ref); win.close(); return }
                if (it.kind === "tab") { apps.open_tab(it.ref, it.title || "", it.icon); win.close(); return }
                if (it.kind === "visit") { apps.open_url(it.ref); win.close(); return }
                if (it.kind === "setting") { apps.remember(input.text, "setting:" + it.ref); apps.open_settings(it.ref); win.close(); return }
                if (it.kind === "action") {
                    if (it.ref === "clipboard") { win.clipMode = true; input.text = ""; merge.restart(); return }
                    apps.run_action(it.ref); win.close(); return
                }
                if (it.kind === "bookmark") { apps.open_url(it.ref); win.close(); return }
                if (it.kind === "calc" || it.kind === "date") { apps.copy_clip(it.ref); win.close() }
            }
            section.property: "section"
            section.criteria: ViewSection.FullString
            // "Title|12 of 179": the title, with the total on the right.
            section.delegate: Item {
                required property string section
                width: ListView.view.width
                height: title.height
                Text {
                    id: title
                    text: section.split("|")[0].toUpperCase()
                    color: win.secondary
                    font.family: win.mono; font.pixelSize: win.px(12, 11); font.letterSpacing: 1.6
                    topPadding: win.px(14); bottomPadding: win.px(6)
                }
                Text {
                    anchors { right: parent.right; rightMargin: win.px(12); baseline: title.baseline }
                    text: section.split("|")[1] || ""
                    color: win.theme.muted
                    font.family: win.mono; font.pixelSize: win.px(12, 11); font.letterSpacing: 1.6
                }
            }
            highlight: Rectangle { color: win.theme.selected; Rectangle { width: 2; height: parent.height; color: win.accent } }
            delegate: Item {
                id: row
                required property int index
                required property string kind
                required property string ref
                required property string display
                required property string subtext
                required property string icon
                required property string group
                required property bool lead
                width: ListView.view.width
                height: win.px(46)
                // Hover shows what a click would open; the selection (Enter) only follows the keyboard.
                Rectangle {
                    anchors.fill: parent
                    color: win.theme.hover
                    visible: hover.containsMouse && !row.ListView.isCurrentItem
                }
                Row {
                    anchors.verticalCenter: parent.verticalCenter
                    x: win.px(14)
                    spacing: win.px(16)
                    Text {
                        visible: row.group !== ""
                        width: win.px(150)
                        text: row.lead ? row.group : ""
                        color: win.secondary
                        font.family: win.mono; font.pixelSize: win.px(15, 12)
                        elide: Text.ElideRight
                        anchors.verticalCenter: parent.verticalCenter
                    }
                    // Fixed width: names stay aligned.
                    Item {
                        width: win.px(40); height: win.px(34); anchors.verticalCenter: parent.verticalCenter
                        readonly property bool isImage: row.kind === "place" && row.icon !== "folder"
                            && win.imageFormats.indexOf(String(row.ref).split(".").pop().toLowerCase()) >= 0
                        // Own drawing or app icon; holds the place while a thumbnail loads.
                        Image {
                            id: drawn
                            readonly property string name: Icons.nameFor(row.kind, row.icon, row.ref)
                            anchors.centerIn: parent
                            visible: name !== "" && !thumb.visible
                            width: win.px(24, 20); height: width
                            sourceSize.width: Math.ceil(width * Screen.devicePixelRatio)
                            sourceSize.height: Math.ceil(height * Screen.devicePixelRatio)
                            source: name ? Icons.url(name, String(row.ListView.isCurrentItem ? win.text : win.label), String(win.accent)) : ""
                        }
                        Image {
                            anchors.centerIn: parent
                            visible: drawn.name === "" && !thumb.visible
                            source: visible && row.icon ? "image://icon/" + win.theme.name + "/" + encodeURIComponent(row.icon) : ""
                            // Sizes icons are drawn for: they blur in between.
                            readonly property int room: win.px(24, 20)
                            width: room < 22 ? 16 : room < 32 ? 22 : 32; height: width
                            sourceSize.width: Math.ceil(width * Screen.devicePixelRatio)
                            sourceSize.height: Math.ceil(height * Screen.devicePixelRatio)
                        }
                        Image {
                            id: thumb
                            anchors.fill: parent
                            visible: status === Image.Ready
                            source: parent.isImage ? apps.thumb(row.ref) : ""
                            asynchronous: true
                            cache: true
                            sourceSize.width: 96; sourceSize.height: 96
                            fillMode: Image.PreserveAspectCrop
                            clip: true
                        }
                    }
                    Text {
                        text: row.kind === "more" ? row.display : box.lit(row.display)
                        textFormat: Text.StyledText
                        color: row.kind === "more" ? (row.ListView.isCurrentItem ? win.accent : win.secondary)
                             : row.ListView.isCurrentItem ? win.text : win.label
                        font.family: win.mono; font.pixelSize: win.px(18, 14)
                        elide: Text.ElideRight
                        width: Math.min(implicitWidth, list.width - win.px(row.group !== "" ? 520 : 360))
                        anchors.verticalCenter: parent.verticalCenter
                    }
                }
                Text {
                    anchors { right: parent.right; rightMargin: win.px(12); verticalCenter: parent.verticalCenter }
                    // A folder keeps its end, the part that tells it apart; a sentence keeps its start.
                    readonly property bool passage: row.subtext.startsWith("…")
                    text: passage ? box.lit(row.subtext) : row.subtext
                    textFormat: passage ? Text.StyledText : Text.PlainText
                    color: win.secondary
                    font.family: win.mono; font.pixelSize: win.px(13, 11)
                    elide: /^[~\/]/.test(row.subtext) ? Text.ElideLeft : Text.ElideRight
                    width: Math.min(implicitWidth, win.px(300))
                    horizontalAlignment: Text.AlignRight
                }
                MouseArea {
                    id: hover
                    anchors.fill: parent
                    hoverEnabled: true
                    onClicked: { list.currentIndex = row.index; list.runCurrent() }
                }
            }
        }

        Rectangle {
            anchors { left: list.left; right: list.right; bottom: list.bottom }
            height: win.px(40)
            visible: list.contentHeight > list.height + 1 && !list.atYEnd
            gradient: Gradient {
                GradientStop { position: 0; color: "transparent" }
                GradientStop { position: 1; color: win.bg }
            }
        }

        // Each hint leaves after its first use.
        Text {
            id: hints
            readonly property var labels: ({ reveal: [win.tr("Shift+Enter"), win.tr("show in folder")],
                                             close: ["Ctrl+W", win.tr("close the window")], quit: ["Ctrl+Q", win.tr("quit the app")] })
            visible: (win.reading || apps.unused_shortcuts.length > 0) && !win.clipMode
            anchors { left: parent.left; right: parent.right; bottom: parent.bottom; margins: win.px(30) }
            textFormat: Text.StyledText
            text: win.reading ? win.tr("Reading your files. They will appear here as soon as it is done.")
                : apps.unused_shortcuts.map(k => '<font color="' + win.label + '">' + labels[k][0] + "</font> " + labels[k][1]).join(" · ")
            color: win.secondary
            font.family: win.mono; font.pixelSize: win.px(13, 11)
            elide: Text.ElideRight
        }

        Text {
            visible: box.nothing
            anchors { left: parent.left; top: header.bottom; margins: win.px(30); topMargin: win.px(22) }
            text: win.tr("No result for “{words}”", { words: input.text.trim() })
            color: win.secondary
            font.family: win.mono; font.pixelSize: win.px(16, 13)
        }
    }

    // Formats Qt can read, for the preview of the highlighted row.
    readonly property var imageFormats: apps.image_formats()
    Rectangle {
        id: preview
        readonly property int at: list.currentIndex
        readonly property var it: win.visible && merged.count > 0 && at >= 0 && at < merged.count ? merged.get(at) : null
        readonly property bool isImage: it !== null && it.kind === "place" && it.icon !== "folder"
            && win.imageFormats.indexOf(String(it.ref).split(".").pop().toLowerCase()) >= 0
        visible: isImage && shot.status !== Image.Error
        x: box.x + box.width + win.px(14); y: box.y
        width: win.px(380)
        height: shot.height + win.px(20)
        color: win.bg; border.color: win.line
        Image {
            id: shot
            x: win.px(10); y: win.px(10)
            width: parent.width - win.px(20)
            height: status === Image.Ready && implicitWidth > 0
                    ? Math.min(width * implicitHeight / implicitWidth, win.px(480)) : win.px(220)
            // Encode each folder: names with # or spaces stay valid.
            source: preview.isImage ? "file://" + String(preview.it.ref).split("/").map(encodeURIComponent).join("/") : ""
            asynchronous: true
            sourceSize.width: 640
            fillMode: Image.PreserveAspectFit
        }
    }
}
