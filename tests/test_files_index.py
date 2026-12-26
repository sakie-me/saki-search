# Copyright (C) 2026 SAKIΞ (https://sakie.me)
# SPDX-License-Identifier: GPL-3.0-only
# Additional terms (credits, name of modified versions): see NOTICE
"""Test the file index on fictional files."""
import json
import os
import shutil
import time
import unittest

from sandbox import HOME

import files_index
import settings


class FileIndexCase(unittest.TestCase):
    def setUp(self):
        self.data = HOME / "data"
        self.data.mkdir()
        self.addCleanup(shutil.rmtree, self.data)
        self.addCleanup(shutil.rmtree, HOME / ".cache/saki", ignore_errors=True)
        self.configure()
        self.index = files_index.FileIndex()

    def configure(self, **conf):
        settings.PATH.parent.mkdir(parents=True, exist_ok=True)
        settings.PATH.write_text(json.dumps({"disks": [str(self.data)], **conf}))
        return settings.load()

    def build(self):
        self.index._build()

    def wait(self, test, seconds=5):
        """Wait until test() is true, and return its last value."""
        end = time.monotonic() + seconds
        while not (found := test()) and time.monotonic() < end:
            time.sleep(0.02)
        return found

    def names(self, query):
        return [os.path.basename(r["path"]) for r in self.index.search(query)]


class UndecodableNames(FileIndexCase):
    def test_one_undecodable_name_does_not_stop_the_scan(self):
        (self.data / "notes.txt").touch()
        open(os.fsencode(self.data) + b"/caf\xe9.txt", "w").close()
        self.build()
        self.assertEqual(self.names("notes"), ["notes.txt"])


class FinalVersion(FileIndexCase):
    def test_a_broken_link_does_not_break_the_search(self):
        (self.data / "report final.txt").touch()
        (self.data / "report final.pdf").symlink_to(self.data / "gone.pdf")
        self.build()
        self.assertEqual(self.names("report final")[0], "report final.txt")


class AllowedAgain(FileIndexCase):
    def test_nested_folders_are_indexed_once(self):
        (self.data / "a/b").mkdir(parents=True)
        (self.data / "a/b/nested.txt").touch()
        self.index.conf = self.configure(forbidden=[str(self.data / "a"), str(self.data / "a/b")])
        self.build()
        self.assertEqual(self.names("nested"), [])
        self.index.apply_settings(self.configure())
        self.wait(lambda: self.names("nested"))
        self.assertEqual(self.names("nested"), ["nested.txt"])


class LiveChanges(FileIndexCase):
    def setUp(self):
        super().setUp()
        self.build()
        self.wait(lambda: str(self.data) in self.index.path_wd)

    def live(self, path):
        return self.wait(lambda: self.index.live.get(str(path)))

    def test_a_folder_that_takes_the_name_of_a_renamed_one_is_watched(self):
        folder = self.data / "photos"
        folder.mkdir()
        self.assertTrue(self.live(folder))
        folder.rename(self.data / "photos old")
        self.assertTrue(self.live(self.data / "photos old"))
        folder.mkdir()
        self.assertTrue(self.live(folder))
        time.sleep(0.2)
        (folder / "beach.txt").touch()
        self.assertTrue(self.live(folder / "beach.txt"))

    def test_files_written_right_after_their_folder_are_seen(self):
        for i in range(200):
            folder = self.data / f"unpacked {i}"
            folder.mkdir()
            for j in range(5):
                (folder / f"piece {i} {j}.txt").touch()
        pieces = lambda: sum("piece" in p for p in list(self.index.live))
        self.wait(lambda: pieces() == 1000)
        self.assertEqual(pieces(), 1000)

    def test_a_folder_is_watched_before_it_is_read(self):
        folder = self.data / "unpacked"
        folder.mkdir()
        self.live(folder)
        self.index.path_wd.clear()
        for _row in self.index._walk(self.index.conf, [(str(self.data), str(folder))], []):
            pass
        self.assertIn(str(folder), self.index.path_wd)

    def test_a_photo_moved_in_keeps_its_own_date(self):
        photo = HOME / "beach.jpg"
        photo.touch()
        os.utime(photo, (1560600000, 1560600000))
        photo.rename(self.data / "beach.jpg")
        self.assertIn("2019 june", self.live(self.data / "beach.jpg")[6])


class LiveSynonyms(FileIndexCase):
    def found(self, means):
        self.index.conf = self.configure(synonyms={"bill": means})
        return self.names("bill")

    def test_new_files_follow_the_same_rules_as_indexed_ones(self):
        self.build()
        for name in ("invoice 7.txt", "beach.txt"):
            (self.data / name).touch()
            self.wait(lambda: str(self.data / name) in self.index.live)
        self.assertEqual(self.found("invoices"), ["invoice 7.txt"])
        self.assertEqual(self.found("invoice 7"), ["invoice 7.txt"])
        self.assertEqual(self.found("\u5199\u771f"), [])


class ShownFolder(FileIndexCase):
    def test_only_the_home_folder_itself_is_shortened(self):
        def where(folder):
            return self.index._result(("", "", "", f"{folder}/a.txt", 0, 0), "")["where"]
        self.assertEqual(where(f"{HOME}/Documents"), "~/Documents")
        self.assertEqual(where(HOME), "~")
        self.assertEqual(where(f"/mnt/backup{HOME}/Documents"), f"/mnt/backup{HOME}/Documents")
        self.assertEqual(where(f"{HOME}2/Documents"), f"{HOME}2/Documents")
