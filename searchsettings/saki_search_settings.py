#!/usr/bin/env python3
# Copyright (C) 2026 SAKIΞ (https://sakie.me)
# SPDX-License-Identifier: GPL-3.0-only
# Additional terms (credits, name of modified versions): see NOTICE
"""Show the settings window for ~/.config/saki/search.json; a second launch brings it to the front."""
import importlib.util
import json
import os
import re
import shutil
import subprocess
import time
import sys
from pathlib import Path

from PyQt6.QtCore import QEvent, QMetaObject, QObject, Qt, QTimer, QUrl, pyqtClassInfo, pyqtProperty, pyqtSignal, pyqtSlot
from PyQt6.QtDBus import QDBusAbstractAdaptor, QDBusConnection, QDBusInterface
from PyQt6.QtGui import QGuiApplication, QIcon
from PyQt6.QtQml import QQmlApplicationEngine

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "search"))
import lang  # noqa: E402
import settings  # noqa: E402
import themes  # noqa: E402
from lang import tr  # noqa: E402

CONF = settings.PATH
SERVICE, OBJECT = "app.saki.SearchSettings", "/Settings"
NO_BUBBLE = 77   # exit status, same as in saki_search.py
CACHE = Path.home() / ".cache/saki"
LEARNED = [Path.home() / ".local/share/saki/choices.json", Path.home() / ".local/share/saki/usage.json"]
RUNTIME = Path(os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}") / "saki-browsers"

# key, label, what it does, parent key (a sub-option shows under its parent)
SOURCES = [
    ("apps", "Apps", "The installed apps.", ""),
    ("windows", "Open windows", "To switch between windows with the keyboard.", ""),
    ("private", "Private browsing windows", "These too. Private tabs, however, are never read.", "windows"),
    ("settings", "System settings", "The pages of System Settings (display, sound, Bluetooth…).", ""),
    ("files", "Files and folders", "By name, on the disks chosen in “Where to look”.", ""),
    ("content", "Text in files", "What is written in documents, notes and PDFs.", ""),
    ("ocr_pdf", "Scanned PDFs", "Reads the text of scanned pages. Takes a little work the first time.", "content"),
    ("ocr_images", "Text in images", "Photos of documents, diagrams. Only in the folders you choose.", "content"),
    ("tabs", "Open tabs", "Firefox and Chrome. Enter brings the tab to the front instead of opening another one.", ""),
    ("bookmarks", "Bookmarks", "The browser's bookmarks.", ""),
    ("history", "Browsing history", "Pages you have visited. Copied to memory only, erased as soon as you turn this off.", ""),
]
# Changing these restarts the content index.
CONTENT_KEYS = {"content", "ocr_pdf", "ocr_images"}


def _missing(key):
    """Return what to say if the optional program a source needs is missing."""
    if key in CONTENT_KEYS and not (shutil.which("recollindex") and importlib.util.find_spec("recoll")):
        return tr("Requires Recoll, which is not installed.")
    if key in ("ocr_pdf", "ocr_images") and not shutil.which("tesseract"):
        return tr("Requires Tesseract, which is not installed.")
    return ""


def _read():
    try:
        return json.loads(CONF.read_text())
    except (OSError, ValueError):
        return {}


def _write(conf):
    """Write the settings in one step: the search never reads them half written."""
    CONF.parent.mkdir(parents=True, exist_ok=True)
    tmp = CONF.with_suffix(".tmp")
    tmp.write_text(json.dumps(conf, ensure_ascii=False, indent=2) + "\n")
    os.replace(tmp, CONF)


def _systemctl(*args):
    subprocess.Popen(["systemctl", "--user", *args], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def _size(paths):
    total = 0
    for p in paths:
        if p.is_file():
            total += p.stat().st_size
        elif p.is_dir():
            for root, _dirs, files in os.walk(p):
                for f in files:
                    try:
                        total += os.lstat(os.path.join(root, f)).st_size
                    except OSError:
                        pass
    return total


def _human(n):
    units = ("bytes", "KB", "MB", "GB")
    for unit in units:
        if n < 1024 or unit == units[-1]:
            return (f"{n:.0f}" if unit == units[0] else f"{n:.1f}").replace(".", lang.decimal_mark()) + " " + tr(unit)
        n /= 1024


def _home(path):
    h = str(Path.home())
    return "~" + path[len(h):] if path == h or path.startswith(h + "/") else path


class Bridge(QObject):
    sectionAsked = pyqtSignal(str)
    changed = pyqtSignal()

    def __init__(self):
        super().__init__()
        self._content_timer = QTimer(singleShot=True, interval=1500)
        self._content_timer.timeout.connect(lambda: _systemctl("restart", "saki-content-index"))

    # --- What the search shows ---------------------------------------------------------
    @pyqtSlot(result="QVariantList")
    def sources(self):
        conf = _read()
        on = {**settings.DEFAULT_SOURCES, **conf.get("sources", {})}
        on["ocr_images"] = bool(on.get("ocr_images")) and bool(conf.get("ocr_images_folders"))
        out = []
        for k, label, hint, parent in SOURCES:
            missing = _missing(k)
            out.append({"key": k, "label": tr(label), "hint": missing or tr(hint), "parent": parent,
                        "on": bool(on.get(k)) and not missing, "missing": bool(missing)})
        return out

    @pyqtSlot(result=str)
    def blocked(self):
        """Return what to do when the search cannot run, else an empty text."""
        try:
            info = dict(l.split("=", 1) for l in subprocess.run(
                ["systemctl", "--user", "show", "-p", "ActiveState,ExecMainStatus", "saki-search"],
                capture_output=True, text=True, timeout=3).stdout.split())
        except (OSError, ValueError, subprocess.SubprocessError):
            return ""
        if info.get("ActiveState") == "active" or info.get("ExecMainStatus") != str(NO_BUBBLE):
            return ""
        return f"python3 {_home(str(HERE.parent / 'uninstall.py'))}"

    @pyqtSlot(str, bool)
    def set_source(self, key, value):
        if key not in {k for k, *_ in SOURCES}:
            return
        conf = _read()
        conf.setdefault("sources", {})[key] = bool(value)
        _write(conf)
        if key == "history" and not value:
            shutil.rmtree(RUNTIME, ignore_errors=True)
        if key in CONTENT_KEYS:
            self._content_timer.start()

    # --- Appearance --------------------------------------------------------------------
    themeChanged = pyqtSignal()

    @pyqtProperty("QVariantMap", notify=themeChanged)
    def theme(self):
        return themes.colors(themes.saved())

    @pyqtSlot(result="QVariantList")
    def theme_list(self):
        names = {"ink": tr("Ink"), "night": tr("Night"), "amber": tr("Amber"), "paper": tr("Paper")}
        return [{**themes.colors(n), "title": names[n]} for n in themes.THEMES]

    @pyqtSlot(str)
    def set_theme(self, name):
        if name in themes.THEMES:
            conf = _read()
            conf["theme"] = name
            _write(conf)
            self.themeChanged.emit()

    # --- Where it looks ----------------------------------------------------------------
    @pyqtSlot(result="QVariantList")
    def disks(self):
        chosen = _read().get("disks", "all")
        everything = settings.roots("all")
        picked = everything if chosen == "all" else settings.roots(chosen)
        return [{"path": p, "label": tr("Home folder") if p == str(Path.home()) else os.path.basename(p),
                 "where": _home(p), "on": p in picked} for p in everything]

    @pyqtSlot(str, bool)
    def set_disk(self, path, value):
        conf = _read()
        everything = settings.roots("all")
        current = everything if conf.get("disks", "all") == "all" else settings.roots(conf["disks"])
        new = [p for p in everything if (p in current or p == path) and not (p == path and not value)]
        # Everything checked = "all": a disk plugged in later is searched too.
        conf["disks"] = "all" if set(new) == set(everything) else [_home(p) for p in new]
        _write(conf)
        self._content_timer.start()

    @pyqtSlot(result="QVariantList")
    def forbidden(self):
        return [{"path": p, "abs": os.path.realpath(os.path.expanduser(p)), "where": _home(os.path.expanduser(p))}
                for p in _read().get("forbidden", [])]

    @pyqtSlot(str)
    def add_forbidden(self, url):
        path = QUrl(url).toLocalFile() if url.startswith("file:") else url
        path = os.path.realpath(os.path.expanduser(path))
        conf = _read()
        lst = conf.setdefault("forbidden", [])
        if path and os.path.isabs(path) and _home(path) not in lst and path not in lst:
            lst.append(_home(path))
            _write(conf)
            self._content_timer.start()

    @pyqtSlot("QStringList")
    def add_forbidden_many(self, paths):
        conf = _read()
        lst = conf.setdefault("forbidden", [])
        for path in paths:
            path = os.path.realpath(os.path.expanduser(path))
            if os.path.isabs(path) and _home(path) not in lst and path not in lst:
                lst.append(_home(path))
        _write(conf)
        self._content_timer.start()

    @pyqtSlot(str, result="QVariantMap")
    def folder(self, path):
        """List a folder for the in-window chooser, without hidden ones; the top level lists the disks."""
        roots = settings.roots("all")
        if not path:
            return {"path": "", "where": tr("Disks"), "parent": "",
                    "items": [{"name": tr("Home folder") if r == str(Path.home()) else os.path.basename(r),
                               "path": r, "sub": _home(r)} for r in roots]}
        items = []
        try:
            with os.scandir(path) as it:
                for e in it:
                    if not e.name.startswith(".") and e.is_dir(follow_symlinks=False):
                        items.append({"name": e.name, "path": e.path, "sub": ""})
        except OSError:
            pass
        items.sort(key=lambda x: x["name"].lower())
        parent = "" if path in roots else os.path.dirname(path)
        return {"path": path, "where": _home(path), "parent": parent, "items": items}

    @pyqtSlot(str)
    def remove_forbidden(self, path):
        conf = _read()
        conf["forbidden"] = [p for p in conf.get("forbidden", []) if p != path]
        _write(conf)
        self._content_timer.start()

    # --- Text in images: only in chosen folders ------------------------------------------
    @pyqtSlot(result="QVariantList")
    def ocr_folders(self):
        return [{"path": p, "abs": os.path.realpath(os.path.expanduser(p)), "where": _home(os.path.expanduser(p))}
                for p in _read().get("ocr_images_folders", [])]

    @pyqtSlot("QStringList")
    def add_ocr_folders(self, paths):
        """Add folders to read, which turns the option on."""
        conf = _read()
        lst = conf.setdefault("ocr_images_folders", [])
        for path in paths:
            path = os.path.realpath(os.path.expanduser(path))
            if path and os.path.isabs(path) and _home(path) not in lst:
                lst.append(_home(path))
        if lst:
            conf.setdefault("sources", {})["ocr_images"] = True
        _write(conf)
        self._content_timer.start()

    @pyqtSlot(str)
    def remove_ocr_folder(self, path):
        """Remove a folder; without any left, the option turns off."""
        conf = _read()
        conf["ocr_images_folders"] = [p for p in conf.get("ocr_images_folders", []) if p != path]
        if not conf["ocr_images_folders"]:
            conf.setdefault("sources", {})["ocr_images"] = False
        _write(conf)
        self._content_timer.start()

    @pyqtSlot(result="QStringList")
    def ignored(self):
        return list(_read().get("ignored_names", []))

    @pyqtSlot(str)
    def add_ignored(self, name):
        name = name.strip()
        conf = _read()
        lst = conf.setdefault("ignored_names", [])
        if name and "/" not in name and name not in lst:
            lst.append(name)
            _write(conf)

    @pyqtSlot(str)
    def remove_ignored(self, name):
        conf = _read()
        conf["ignored_names"] = [n for n in conf.get("ignored_names", []) if n != name]
        _write(conf)

    # --- Synonyms ----------------------------------------------------------------------
    @pyqtSlot(result="QVariantList")
    def synonyms(self):
        return [{"word": k, "means": v} for k, v in _read().get("synonyms", {}).items()]

    @pyqtSlot(str, str)
    def add_synonym(self, word, means):
        word, means = word.strip().lower(), means.strip().lower()
        if word and means and word != means:
            conf = _read()
            conf.setdefault("synonyms", {})[word] = means
            _write(conf)

    @pyqtSlot(str)
    def remove_synonym(self, word):
        conf = _read()
        conf.get("synonyms", {}).pop(word, None)
        _write(conf)

    # --- The index ---------------------------------------------------------------------
    @pyqtSlot(result="QVariantMap")
    def index_info(self):
        names = [CACHE / n for n in ("files.db", "files.db-wal", "files.db-shm")] + list(CACHE.glob("meta.*"))
        content = [CACHE / "recoll"]
        learned = [p for p in LEARNED if p.exists()]
        return {"where": _home(str(CACHE)),
                "names": _human(_size(names)), "content": _human(_size(content)),
                "learned": _human(_size(learned)), "memory": _human(_size([RUNTIME]))}

    # --- About -------------------------------------------------------------------------
    @pyqtSlot(result="QVariantMap")
    def about(self):
        """Return the credits that NOTICE asks every copy to show, and the repository's address from it."""
        notice = HERE.parent / "NOTICE"
        try:
            found = re.search(r"^Original repository: (https://\S+)", notice.read_text(), re.M)
        except OSError:
            found = None
        return {"repository": found[1].removeprefix("https://") if found else "", "license": _home(str(HERE.parent / "LICENSE"))}

    @pyqtSlot(result="QVariantMap")
    def content_progress(self):
        """Read Recoll's status file; phases (recoll/idxstatus.h): 1 files ... 5 closing, 6 watching, 7 done."""
        out = {"running": False, "waiting": False, "percent": -1, "done_text": "", "total": 0, "total_text": ""}
        try:
            info = dict(l.split("=", 1) for l in subprocess.run(
                ["systemctl", "--user", "show", "-p", "ActiveState,ExecMainStartTimestampMonotonic",
                 "saki-content-index"], capture_output=True, text=True, timeout=3).stdout.split())
        except (OSError, ValueError, subprocess.SubprocessError):
            return out
        if info.get("ActiveState") != "active":
            return out
        started = time.time() - (time.monotonic() - int(info.get("ExecMainStartTimestampMonotonic", 0)) / 1e6)
        status = CACHE / "recoll" / "idxstatus.txt"
        try:
            if status.stat().st_mtime < started:   # Older than the service: its first 60 s, waiting.
                out.update(running=True, waiting=True)
                return out
            st = {k.strip(): v.strip() for k, v in (l.split("=", 1) for l in status.read_text().splitlines() if "=" in l)}
        except (OSError, ValueError):
            return out
        phase = int(st.get("phase", 0) or 0)
        if 1 <= phase <= 5:
            done, total = int(st.get("filesdone", 0) or 0), int(st.get("totfiles", 0) or 0)
            out.update(running=True, done_text=lang.number(done), total=total, total_text=lang.number(total),
                       percent=min(99, int(100 * done / total)) if total else -1)
        return out

    @pyqtSlot()
    def rebuild(self):
        """Delete the file index, which the search service rebuilds when it starts; keep the content index."""
        for n in ("files.db", "files.db-wal", "files.db-shm", "files.settings.json"):
            (CACHE / n).unlink(missing_ok=True)
        _systemctl("restart", "saki-search")

    @pyqtSlot()
    def delete_index(self):
        """Delete both indexes while their services are stopped, then start them again."""
        subprocess.run(["systemctl", "--user", "stop", "saki-search", "saki-content-index"],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=30)
        for file in [*CACHE.glob("files.*"), *CACHE.glob("meta.*")]:
            file.unlink(missing_ok=True)
        shutil.rmtree(CACHE / "recoll", ignore_errors=True)
        shutil.rmtree(RUNTIME, ignore_errors=True)
        _systemctl("start", "saki-search", "saki-content-index")

    @pyqtSlot()
    def forget_learned(self):
        """Forget picks and launches, with the service stopped or it would write them back."""
        subprocess.run(["systemctl", "--user", "stop", "saki-search"],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=30)
        for p in LEARNED:
            p.unlink(missing_ok=True)
        _systemctl("start", "saki-search")



class MouseNav(QObject):
    """Handle the mouse back and forward buttons, which QML mouse areas would swallow."""
    def __init__(self, root):
        super().__init__()
        self.root = root

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Type.MouseButtonPress:
            which = {Qt.MouseButton.BackButton: "goBack", Qt.MouseButton.ForwardButton: "goForward"}
            if event.button() in which:
                QMetaObject.invokeMethod(self.root, which[event.button()])
                return True
        return False

@pyqtClassInfo("D-Bus Interface", SERVICE)
class Adaptor(QDBusAbstractAdaptor):
    """Receive a second launch over D-Bus."""
    @pyqtSlot(str)
    def Open(self, section):
        self.parent().sectionAsked.emit(section)


def main():
    asked = sys.argv[1] if len(sys.argv) > 1 else "sources"
    app = QGuiApplication(sys.argv)
    app.setApplicationName("saki-search-settings")
    app.setDesktopFileName("saki-search-settings")
    app.setWindowIcon(QIcon.fromTheme("system-search"))

    bus = QDBusConnection.sessionBus()
    bridge = Bridge()
    Adaptor(bridge)
    bus.registerObject(OBJECT, bridge)
    if not bus.registerService(SERVICE):
        QDBusInterface(SERVICE, OBJECT, SERVICE, bus).call("Open", asked)
        return 0

    engine = QQmlApplicationEngine()
    engine.rootContext().setContextProperty("cfg", bridge)
    engine.rootContext().setContextProperty("texts", lang.TEXTS)
    engine.rootContext().setContextProperty("startSection", asked)
    engine.load(QUrl.fromLocalFile(str(HERE / "Settings.qml")))
    if not engine.rootObjects():
        return 1
    nav = MouseNav(engine.rootObjects()[0])
    app.installEventFilter(nav)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
