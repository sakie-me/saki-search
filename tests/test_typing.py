# Copyright (C) 2026 SAKIΞ (https://sakie.me)
# SPDX-License-Identifier: GPL-3.0-only
# Additional terms (credits, name of modified versions): see NOTICE
"""Test the window while slow sources are searched, on fictional files."""
import contextlib
import io
import time
import unittest
from unittest import mock

import sandbox

from PyQt6.QtCore import QEventLoop, QTimer, QUrl
from PyQt6.QtGui import QGuiApplication
from PyQt6.QtQml import QQmlApplicationEngine, QQmlExpression, qmlContext
from PyQt6.QtQuick import QQuickItem

import bubble
import desktop
import lang
import saki_search
import settings
import settings_index
import system

SLOW = 0.3   # seconds, one search of the files
app = QGuiApplication.instance() or QGuiApplication([])
app.setQuitOnLastWindowClosed(False)


def spin(ms):
    loop = QEventLoop()
    QTimer.singleShot(int(ms), loop.quit)
    loop.exec()


class SlowBridge(saki_search.AppsBridge):
    searched = ()

    def places_search(self, query):
        self.searched += (query,)
        time.sleep(SLOW)
        shown = self._shown.get("mine", 3) if self._shown.get("query") == query else 3
        self._shown = {"query": query, "mine": shown, "prog": 4}
        return [{"path": f"/files/{query}-{i}.txt", "name": f"{query}-{i}.txt", "where": "~", "dir": False,
                 "kind": "document", "section": "Files", "guess": False, "program": False,
                 "more": 50 - shown, "left": 50 - shown} for i in range(shown)]


class Typing(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with mock.patch.object(desktop, "settings_pages", return_value=[]):
            cls.bridge = SlowBridge()
        cls.engine = QQmlApplicationEngine()
        cls.engine.addImageProvider("icon", saki_search.Icons())
        cls.engine.rootContext().setContextProperty("apps", cls.bridge)
        cls.engine.rootContext().setContextProperty("texts", lang.TEXTS)
        cls.engine.load(QUrl.fromLocalFile(str(sandbox.ROOT / "search/Search.qml")))
        cls.window = cls.engine.rootObjects()[0]

        def items(item):
            yield item
            for child in item.childItems():
                yield from items(child)
        cls.list = next(i for i in items(cls.window.contentItem())
                        if isinstance(i, QQuickItem) and i.metaObject().className().startswith("QQuickListView"))

    @classmethod
    def tearDownClass(cls):
        del cls.engine

    def setUp(self):
        for patch in (mock.patch.object(settings_index, "search", return_value=[]),
                      mock.patch.object(system, "can_open", return_value=True)):
            patch.start()
            self.addCleanup(patch.stop)
        launch = mock.patch.object(bubble, "launch")
        self.launch = launch.start()
        self.addCleanup(launch.stop)
        self.bridge.searched = ()
        self.window.open()
        spin(100)
        self.addCleanup(self.window.close)

    def js(self, code):
        expression = QQmlExpression(qmlContext(self.list), self.list, code)
        value, _undefined = expression.evaluate()
        self.assertFalse(expression.hasError(), expression.error().toString())
        return value

    def type(self, text):
        self.js(f'input.text = "{text}"')

    def names(self):
        return self.js('(() => { const o = []; for (let i = 0; i < merged.count; i++) o.push(merged.get(i).display); '
                       'return o.join("|") })()').split("|")

    def test_the_window_never_waits_for_a_slow_source(self):
        beats = [time.perf_counter()]
        timer = QTimer()
        timer.timeout.connect(lambda: beats.append(time.perf_counter()))
        timer.start(1)
        self.type("plan")
        spin(40 + SLOW * 1000 + 200)
        timer.stop()
        self.assertIn("plan-0.txt", self.names())
        self.assertLess(max(b - a for a, b in zip(beats, beats[1:])), SLOW * 0.7)

    def test_only_the_last_text_is_shown(self):
        found = []
        self.bridge.found.connect(lambda query, rows: found.append(query))
        for text in ("p", "pl", "pla", "plan"):
            self.type(text)
            spin(70)
        spin(SLOW * 2000 + 200)
        self.assertEqual(found, ["plan", "plan"])   # The files, then every source.
        self.assertEqual(self.names()[0], "plan-0.txt")

    def test_enter_waits_for_the_rows_of_the_typed_text(self):
        self.type("plan")
        spin(SLOW * 1000 + 200)
        self.type("bill")
        self.js("box.enter(false)")
        self.launch.assert_not_called()
        spin(SLOW * 1000 + 200)
        self.launch.assert_called_once_with("file", "/files/bill-0.txt")
        self.assertFalse(self.window.isVisible())

    def test_typing_again_cancels_an_early_enter(self):
        self.type("plan")
        self.js("box.enter(false)")
        self.type("plans")
        spin(SLOW * 2000 + 200)
        self.launch.assert_not_called()

    def test_see_more_keeps_the_selected_row(self):
        self.type("plan")
        spin(SLOW * 1000 + 200)
        self.assertEqual(self.list.property("count"), 4)
        self.list.setProperty("currentIndex", 3)
        self.js("box.enter(false)")
        spin(SLOW * 1000 + 200)
        self.assertEqual(self.list.property("count"), 44)
        self.assertEqual(self.list.property("currentIndex"), 3)

    def test_a_calculation_is_shown_without_the_files(self):
        self.type("12*7")
        spin(100)
        self.assertEqual(self.bridge.searched, ())
        self.assertTrue(self.names()[0].endswith("84"), self.names())

    def test_the_window_opens_and_closes_while_the_disk_is_busy(self):
        with mock.patch.object(self.bridge.index, "reload", side_effect=lambda: time.sleep(SLOW)):
            for _ in range(3):
                self.window.close()
                start = time.perf_counter()
                self.window.toggle()
                spin(60)
                self.assertTrue(self.window.isVisible())
                self.window.toggle()
                self.assertFalse(self.window.isVisible())
                self.assertLess(time.perf_counter() - start, SLOW * 0.7)
            spin(SLOW * 1000 + 100)

    def test_an_app_does_not_wait_for_the_files(self):
        new = {"id": "sakitest.desktop", "name": "Sakitest", "generic": "", "icon": "x", "nameWords": ["sakitest"],
               "genericWords": [], "tags": []}
        self.bridge.index.apps.append(new)
        self.addCleanup(self.bridge.index.apps.remove, new)
        self.type("sakit")
        spin(SLOW * 1000 * 0.7)
        self.assertEqual(self.names(), ["Sakitest"])
        spin(SLOW * 1000)
        self.assertEqual(self.names()[:2], ["Sakitest", "sakit-0.txt"])

    def test_a_new_app_shows_up_once_the_apps_are_read_again(self):
        self.type("sakitest")
        spin(SLOW * 1000 + 200)
        self.assertNotIn("Sakitest", self.names())
        new = {"id": "sakitest.desktop", "name": "Sakitest", "generic": "", "icon": "x", "nameWords": ["sakitest"],
               "genericWords": [], "tags": []}
        with mock.patch.object(self.bridge.index, "reload",
                               side_effect=lambda: self.bridge.index.apps.append(new)):
            self.bridge.reload()
            spin(100)
        self.bridge.index.apps.remove(new)
        self.assertIn("Sakitest", self.names())

    def test_the_settings_apply_before_the_window_shows(self):
        conf = {**settings.load(), "forbidden": ["/private"]}
        with mock.patch.object(settings, "load", return_value=conf), \
                mock.patch.object(settings, "stamp", return_value="changed"), \
                mock.patch.object(self.bridge.index, "reload", side_effect=lambda: time.sleep(SLOW)):
            self.bridge.reload()
            self.assertEqual(self.bridge.files.conf["forbidden"], ["/private"])
            spin(SLOW * 1000 + 100)

    def test_a_failing_source_does_not_hide_the_others(self):
        self.bridge.files.conf["sources"]["tabs"] = True
        with mock.patch.object(saki_search.browsers, "tabs", side_effect=OSError), \
                contextlib.redirect_stderr(io.StringIO()):
            self.type("plan")
            spin(SLOW * 1000 + 200)
        self.assertIn("plan-0.txt", self.names())


if __name__ == "__main__":
    unittest.main()
