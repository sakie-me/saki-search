# Copyright (C) 2026 SAKIΞ (https://sakie.me)
# SPDX-License-Identifier: GPL-3.0-only
# Additional terms (credits, name of modified versions): see NOTICE
"""Test what is read from the browsers, on fictional profiles."""
import shutil
import sqlite3
import unittest

from sandbox import HOME

import browsers


class History(unittest.TestCase):
    def setUp(self):
        profile = HOME / ".mozilla/firefox/test.default"
        profile.mkdir(parents=True)
        self.addCleanup(shutil.rmtree, HOME / ".mozilla")
        self.addCleanup(browsers.purge, keep_sources=False)
        con = sqlite3.connect(profile / "places.sqlite")
        con.execute("CREATE TABLE moz_places (title, url, frecency, hidden)")
        con.executemany("INSERT INTO moz_places VALUES (?, ?, ?, 0)", [
            ("Caf\u00e9 du coin", "https://example.org/1", 5), ("Tea house", "https://example.org/2", 9),
            (None, "https://example.org/3", 1)])
        con.commit()
        con.close()

    def test_accents_are_ignored(self):
        for query in ("caf\u00e9", "cafe", "CAF\u00c9 coin"):
            self.assertEqual([h["title"] for h in browsers.history(query)], ["Caf\u00e9 du coin"], query)

    def test_plain_titles_are_still_found(self):
        self.assertEqual([h["title"] for h in browsers.history("tea")], ["Tea house"])
