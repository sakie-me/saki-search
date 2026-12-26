# Copyright (C) 2026 SAKIΞ (https://sakie.me)
# SPDX-License-Identifier: GPL-3.0-only
# Additional terms (credits, name of modified versions): see NOTICE
"""Test the search inside files, with a real Recoll index of fictional files."""
import json
import shutil
import subprocess
import unittest

from sandbox import HOME

import content_index
import settings


@unittest.skipUnless(shutil.which("recollindex"), "Recoll is not installed")
class ContentSearch(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = HOME / "texts"
        folder.mkdir()
        (folder / "one.txt").write_text("the boiler makes noise and steam")
        (folder / "many.txt").write_text("two boilers were repaired")
        settings.PATH.parent.mkdir(parents=True, exist_ok=True)
        settings.PATH.write_text(json.dumps({"disks": [str(folder)]}))
        content_index.write_config()
        subprocess.run(["recollindex", "-c", str(content_index.CONFDIR)], check=True, capture_output=True)

    def names(self, query):
        return sorted(r["name"] for r in content_index.search(query))

    def test_a_capital_letter_changes_nothing(self):
        for query in ("boiler", "Boiler", "BOILER"):
            self.assertEqual(self.names(query), ["many.txt", "one.txt"], query)

    def test_operators_are_plain_words(self):
        self.assertEqual(self.names("AND boiler"), ["one.txt"])
