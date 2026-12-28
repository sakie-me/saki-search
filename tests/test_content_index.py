# Copyright (C) 2026 SAKIΞ (https://sakie.me)
# SPDX-License-Identifier: GPL-3.0-only
# Additional terms (credits, name of modified versions): see NOTICE
"""Test the search inside files, with a real Recoll index of fictional files."""
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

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
        (folder / "boiler.mat").write_text("boiler material")
        private, inside = HOME / "private", folder / "private"
        for hidden in (private, inside):
            hidden.mkdir()
            (hidden / "secret.txt").write_text("the boiler nobody may find")
        settings.PATH.parent.mkdir(parents=True, exist_ok=True)
        settings.PATH.write_text(json.dumps({"disks": [str(folder), str(private)],
                                             "forbidden": [str(private), str(inside)]}))
        content_index.write_config()
        subprocess.run(["recollindex", "-c", str(content_index.CONFDIR)], check=True, capture_output=True)

    def names(self, query):
        return sorted(r["name"] for r in content_index.search(query))

    def test_a_capital_letter_changes_nothing(self):
        for query in ("boiler", "Boiler", "BOILER"):
            self.assertEqual(self.names(query), ["many.txt", "one.txt"], query)

    def test_operators_are_plain_words(self):
        self.assertEqual(self.names("AND boiler"), ["one.txt"])

    def test_a_forbidden_folder_is_never_read(self):
        self.assertNotIn("secret.txt", self.names("boiler"))
        self.assertEqual(self.names("nobody"), [])

    def test_the_text_of_data_files_is_not_read(self):
        self.assertEqual(self.names("material"), [])

    def test_nothing_is_read_when_every_folder_is_forbidden(self):
        folder = str(HOME / "texts")
        conf = {**settings.load(), "roots": [folder], "forbidden": [folder]}
        with tempfile.TemporaryDirectory() as other, mock.patch.object(content_index, "CONFDIR", Path(other)):
            content_index.write_config(conf)
            subprocess.run(["recollindex", "-c", other], capture_output=True)
            self.assertEqual(content_index.search("boiler"), [])
