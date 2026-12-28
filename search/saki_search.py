#!/usr/bin/env python3
# Copyright (C) 2026 SAKIΞ (https://sakie.me)
# SPDX-License-Identifier: GPL-3.0-only
# Additional terms (credits, name of modified versions): see NOTICE
"""Show the search window, kept in the background; a second launch toggles it over D-Bus."""
import os
import queue
import sys
import traceback
from pathlib import Path

from PyQt6.QtCore import Qt, QSize, QTimer, QObject, QUrl, pyqtClassInfo, pyqtProperty, pyqtSignal, pyqtSlot

import threading

from apps import AppIndex

import settings
import files_index
from files_index import FileIndex
from learning import Choices, Shortcuts
import desktop
import system
import settings_index
import answers
import tabs
import browsers
import bubble
import themes
import lang
from lang import tr
import content_index
from PyQt6.QtDBus import QDBusAbstractAdaptor, QDBusConnection, QDBusInterface
from PyQt6.QtGui import QColor, QGuiApplication, QIcon, QPainter
from PyQt6.QtQml import QQmlApplicationEngine
from PyQt6.QtQuick import QQuickImageProvider

SERVICE, PATH, IFACE = "app.saki.Search", "/Search", "app.saki.Search"


MORE_STEP = 40   # rows added by one "See more"


@pyqtClassInfo("D-Bus Interface", IFACE)
class Adaptor(QDBusAbstractAdaptor):
    def __init__(self, parent, window):
        super().__init__(parent)
        self.window = window

    def _to_primary(self):
        # Take the largest screen: Qt's primaryScreen() does not follow KDE's screen priority.
        screen = max(QGuiApplication.screens(), key=lambda sc: sc.size().width() * sc.size().height(), default=None)
        if screen is not None and self.window.screen() is not screen:
            self.window.setScreen(screen)
            self.window.setGeometry(screen.geometry())

    @pyqtSlot()
    def Toggle(self):
        if not self.window.isVisible():
            self._to_primary()
        self.window.toggle()

    @pyqtSlot(str)
    def SetWindows(self, text):
        """Receive the windows, pushed by the KWin script on every change."""
        system.set_windows(text)

    @pyqtSlot(str)
    def Search(self, text):
        self._to_primary()
        self.window.openWith(text)


class Icons(QQuickImageProvider):
    """Provide image://icon/THEME/NAME, from the desktop's icon theme or the app's own file."""

    def __init__(self):
        super().__init__(QQuickImageProvider.ImageType.Pixmap)

    def requestPixmap(self, name, size):
        theme, name = name.split("/", 1)
        colors = themes.colors(theme)
        name = QUrl.fromPercentEncoding(name.encode())
        icon = QIcon(name) if os.path.isabs(name) else QIcon.fromTheme(name)
        if icon.isNull():
            icon = QIcon.fromTheme("application-x-executable")
        picture = icon.pixmap(size if size.width() > 0 else QSize(48, 48), 1.0)
        if icon.isMask() or name.endswith("-symbolic") or self._lost(picture, colors["light"]):
            paint = QPainter(picture)
            paint.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceIn)
            paint.fillRect(picture.rect(), QColor(colors["label"]))
            paint.end()
        return picture, picture.size()

    @staticmethod
    def _lost(picture, light):
        """Tell whether a picture is near-black on a dark background, or near-white on a light one."""
        small = picture.toImage().scaled(12, 12, transformMode=Qt.TransformationMode.SmoothTransformation)
        colors = [small.pixelColor(x, y) for x in range(12) for y in range(12)]
        seen = [c for c in colors if c.alpha() > 60]
        if light:
            return bool(seen) and all(c.value() > 215 and c.saturation() < 30 for c in seen)
        return bool(seen) and all(c.value() < 70 for c in seen)


class AppsBridge(QObject):
    """Expose the search to QML as `apps`."""
    shortcutsChanged = pyqtSignal()
    themeChanged = pyqtSignal()
    found = pyqtSignal(str, "QVariantMap")   # text, {source: rows}
    _ready = pyqtSignal(str, "QVariantMap")
    reloaded = pyqtSignal()
    _read_again = pyqtSignal(str)

    def __init__(self):
        super().__init__()
        self.index = AppIndex()
        self.index.reload()
        self.files = FileIndex()
        self.files.apply_settings(self.files.conf)
        threading.Thread(target=self.files._vocabulary, daemon=True).start()
        self.choices = Choices()
        self.shortcuts = Shortcuts()
        self.index.choices = self.files.choices = self.choices
        self._theme = themes.saved()
        self._shown = {}   # Rows shown per section for the current text.
        self._asked = queue.SimpleQueue()
        # Emitted by the thread below, received by the window's.
        self._ready.connect(self.found, Qt.ConnectionType.QueuedConnection)
        threading.Thread(target=self._look_loop, daemon=True).start()
        self._settings_stamp = None
        self._reloading = threading.Lock()
        self._read_again.connect(self._show_reloaded, Qt.ConnectionType.QueuedConnection)

    @pyqtProperty("QVariantMap", notify=themeChanged)
    def theme(self):
        return themes.colors(self._theme)

    @pyqtSlot()
    def reload(self):
        """Apply the settings at once, then read the rest in the background: a busy disk must not delay the window."""
        if self._settings_stamp != (stamp := settings.stamp()):
            self._settings_stamp = stamp
            self.files.conf = settings.load()
        if self._reloading.acquire(blocking=False):
            threading.Thread(target=self._reload, daemon=True).start()

    def _reload(self):
        try:
            self.files.warm()
            system.opening()
            self.index.reload()
            system.reload_window_apps()
            self.files.apply_settings(settings.load())
            if not self.files.conf["sources"].get("history", False):
                browsers.purge(keep_sources=False)
            self._read_again.emit(themes.saved())
        except Exception:
            traceback.print_exc()
        finally:
            self._reloading.release()

    @pyqtSlot(str)
    def _show_reloaded(self, theme):
        if self._theme != theme:
            self._theme = theme
            self.themeChanged.emit()
        self.reloaded.emit()

    @pyqtSlot(str)
    def look(self, query):
        """Search the slow sources in the background, and emit `found` for the files, then for all of them."""
        self._asked.put(query)

    def _look_loop(self):
        sources = {"places": self.places_search, "tabs": self.tabs_search, "bookmarks": self.bookmarks_search,
                   "history": self.history_search, "content": self.content_search}
        while True:
            query = self._asked.get()
            rows = {}
            for name, search in sources.items():
                if not self._asked.empty():
                    break
                try:
                    rows[name] = search(query)
                except Exception:   # One failing source must not hide the others.
                    traceback.print_exc()
                    rows[name] = []
                if name == "places" and self._asked.empty():
                    self._ready.emit(query, dict(rows))
            else:
                self._ready.emit(query, rows)

    def places_search(self, query):
        if not self.files.conf["sources"].get("files", True):
            return []
        if self._shown.get("query") != query:
            self._shown = {"query": query, "mine": 12, "prog": 4}
        return self.files.search(query, limit=self._shown["mine"], prog_limit=self._shown["prog"])

    @pyqtSlot(str, str)
    def places_more(self, query, which):
        if self._shown.get("query") == query and which in ("mine", "prog"):
            self._shown[which] += MORE_STEP

    @pyqtSlot(str, result=bool)
    def enabled(self, source):
        return bool(self.files.conf["sources"].get(source, True))

    @pyqtSlot(str, result=str)
    def thumb(self, path):
        """Return KDE's thumbnail (freedesktop cache, md5 of the URI), else the file itself."""
        import hashlib
        import urllib.parse
        home = os.path.expanduser("~/.cache/thumbnails")
        for safe in ("/!$&'()*+,;=:@~", "/"):   # How Qt encodes a URI, then a stricter form.
            uri = "file://" + urllib.parse.quote(path, safe=safe)
            name = hashlib.md5(uri.encode()).hexdigest() + ".png"
            for size in ("normal", "large", "x-large"):
                cached = f"{home}/{size}/{name}"
                if os.path.exists(cached):
                    return "file://" + cached
        return "file://" + urllib.parse.quote(path, safe="/")

    @pyqtSlot(result="QStringList")
    def image_formats(self):
        """Return the image extensions Qt can show here."""
        from PyQt6.QtGui import QImageReader
        return [bytes(f).decode().lower() for f in QImageReader.supportedImageFormats()]

    @pyqtSlot(str, str, result=int)
    def learned(self, query, target):
        """Return how strongly `target` ("app:<id>" or "file:<path>") was picked for this text before."""
        return self.choices.boost(query, target)

    @pyqtSlot(str, str)
    def remember(self, query, target):
        """Remember a pick; one corrected right after does not count as a use."""
        for slip in self.choices.remember(query, target):
            if slip.startswith("app:"):
                self.index.forget_launch(slip[4:])

    # Return the open windows, for an empty field.
    @pyqtSlot(result="QVariantList")
    def windows(self):
        src = self.files.conf["sources"]
        return system.windows(src.get("private", False)) if src.get("windows", True) else []

    @pyqtSlot(str, result="QVariantList")
    def windows_matching(self, query):
        src = self.files.conf["sources"]
        return system.windows_matching(query, src.get("private", False)) if src.get("windows", True) else []

    @pyqtSlot(result=bool)
    def reading_files(self):
        """Tell whether the files are being read for the first time, or again from nothing."""
        return (self.files.building and not files_index.DB.exists()
                and self.files.conf["sources"].get("files", True))

    @pyqtProperty("QStringList", notify=shortcutsChanged)
    def unused_shortcuts(self):
        return self.shortcuts.unused()

    def _used(self, name):
        if self.shortcuts.use(name):
            self.shortcutsChanged.emit()

    @pyqtSlot(str)
    def activate_window(self, match_id):
        system.activate_window(match_id)

    @pyqtSlot(str, bool, str, bool)
    def close_windows(self, match_id, whole_app, desktop_id, quit_app):
        if match_id or system.window_of_app(desktop_id):
            self._used("quit" if quit_app else "close")
        system.close_windows(match_id, whole_app, desktop_id, quit_app)

    @pyqtSlot(str, result="QVariantList")
    def actions(self, query):
        return system.actions(query)

    @pyqtSlot(str)
    def run_action(self, aid):
        system.run_action(aid)

    @pyqtSlot(str, result="QVariantList")
    def clipboard(self, query):
        return system.clipboard(query)

    @pyqtSlot(str)
    def copy_clip(self, text):
        system.copy_clip(text)

    def content_search(self, query):
        # Read once: if this process can reach the network, file contents are never read.
        if not hasattr(self, "_content_ok"):
            self._content_ok = content_index.network_blocked()
        if not (self._content_ok and self.files.conf["sources"].get("content", True)):
            return []
        # Recoll forgets excluded and deleted files only after 30 s or more.
        return [r for r in content_index.search(query)
                if self.files.allowed_path(r["path"]) and os.path.lexists(r["path"])]

    def tabs_search(self, query):
        return browsers.tabs(query) if self.files.conf["sources"].get("tabs", True) else []

    def history_search(self, query):
        if not self.files.conf["sources"].get("history", False):
            if browsers.CACHE.exists():
                browsers.purge(keep_sources=False)
            return []
        return browsers.history(query)

    def bookmarks_search(self, query):
        return browsers.bookmarks(query) if self.files.conf["sources"].get("bookmarks", True) else []

    @pyqtSlot(str, result="QVariantList")
    def answers(self, query):
        return answers.answers(query)

    @pyqtSlot(str, str, str)
    def open_tab(self, url, title, browser):
        if tabs.activate(url, browser):
            # Wayland: KWin raises the browser once the window title has followed the tab.
            QTimer.singleShot(250, lambda: system.raise_browser(browsers.DESKTOP.get(browser, browser), title))
        else:
            QTimer.singleShot(700, lambda: system.raise_browser(system.default_browser()))

    @pyqtSlot(str)
    def open_url(self, url):
        """Open an address in the default browser."""
        bubble.launch("url", url)
        QTimer.singleShot(700, lambda: system.raise_browser(system.default_browser()))

    @pyqtSlot(str, result="QVariantList")
    def settings_search(self, query):
        return settings_index.search(query) if self.files.conf["sources"].get("settings", True) else []

    @pyqtSlot(str)
    def open_settings(self, kcm):
        """Open a settings page."""
        bubble.launch("settings", kcm)

    @pyqtSlot(str, bool)
    def open_place(self, path, reveal):
        if reveal:
            self._used("reveal")
        elif not system.can_open(path):
            system.notify(tr("No app opens this file"), os.path.basename(path))
            return
        bubble.launch("reveal" if reveal else "file", path)

    @pyqtSlot(str, result="QVariantList")
    def search(self, query):
        return self.index.search(query)

    @pyqtSlot(str)
    def launch(self, app_id):
        wid = system.window_of_app(app_id)
        self.index.launch(app_id, run=not wid)
        if wid:
            system.activate_window(wid)


NO_BUBBLE = 77   # exit status the service does not restart on (RestartPreventExitStatus)


def _log_error(kind, value, tb):
    # PyQt aborts the process on an error inside a slot unless a hook is set.
    traceback.print_exception(kind, value, tb)


def main():
    sys.excepthook = _log_error
    bus = QDBusConnection.sessionBus()
    app = QGuiApplication(sys.argv)
    app.setDesktopFileName("saki-search")
    app.setQuitOnLastWindowClosed(False)

    if not bus.registerService(SERVICE):
        QDBusInterface(SERVICE, PATH, IFACE, bus).call("Toggle")
        return 0

    # systemd starts the service even without its network-less bubble: then nothing is read or shown.
    if not content_index.network_blocked():
        print("Network reachable: Saki Search refuses to run. Start it with its service "
              "(systemctl --user start saki-search).", file=sys.stderr)
        if "INVOCATION_ID" in os.environ:
            bubble.warn_cannot_start()
        return NO_BUBBLE

    # The window's thread waits at most this long for the ones reading the disks.
    sys.setswitchinterval(0.0005)
    engine = QQmlApplicationEngine()
    engine.addImageProvider("icon", Icons())
    bridge = AppsBridge()
    bridge.files.scan_at_start()
    browsers.purge(keep_sources=bridge.files.conf["sources"].get("history", False))
    browsers.tabs("")   # Decodes the session file once, in the background.
    engine.rootContext().setContextProperty("apps", bridge)
    engine.rootContext().setContextProperty("texts", lang.TEXTS)
    engine.load(QUrl.fromLocalFile(str(Path(__file__).resolve().with_name("Search.qml"))))
    if not engine.rootObjects():
        return 1
    window = engine.rootObjects()[0]

    holder = QObject()
    Adaptor(holder, window)
    bus.registerObject(PATH, holder)
    desktop.start()
    if "--show" in sys.argv:
        window.open()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
