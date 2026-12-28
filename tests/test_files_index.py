# Copyright (C) 2026 SAKIΞ (https://sakie.me)
# SPDX-License-Identifier: GPL-3.0-only
# Additional terms (credits, name of modified versions): see NOTICE
"""Test the file index on fictional files."""
import json
import os
import shutil
import sqlite3
import time
import unittest
from unittest import mock

from sandbox import HOME

import files_index
import settings

files_index.GATHER = 0.1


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


class InnerCapitals(FileIndexCase):
    def test_a_name_with_inner_capitals_is_found_whole_or_in_parts(self):
        (self.data / "GitHub notes.txt").touch()
        (self.data / "iPhone12.txt").touch()
        self.build()
        for query in ("github", "GitHub", "git hub", "githu", "github notes"):
            self.assertEqual(self.names(query), ["GitHub notes.txt"], query)
        for query in ("iphone", "iphone 12", "iphone12"):
            self.assertEqual(self.names(query), ["iPhone12.txt"], query)

    def test_a_folder_with_inner_capitals_finds_its_files(self):
        (self.data / "GitHub").mkdir()
        (self.data / "GitHub/todo.txt").touch()
        self.build()
        self.assertEqual(self.names("github todo"), ["todo.txt"])
        self.assertEqual(self.names("github")[0], "GitHub")

    def test_an_index_made_with_other_words_is_rebuilt(self):
        (self.data / "notes.txt").touch()
        self.build()
        old = json.loads(files_index.BUILT_WITH.read_text())
        del old["words"]
        files_index.BUILT_WITH.write_text(json.dumps(old))
        before = files_index.DB.stat().st_ino
        self.index.apply_settings(self.configure())
        self.assertTrue(self.wait(lambda: files_index.DB.stat().st_ino != before))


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


class LargeCopy(FileIndexCase):
    def setUp(self):
        super().setUp()
        self.addCleanup(setattr, files_index, "LIVE_MAX", files_index.LIVE_MAX)
        files_index.LIVE_MAX = 20
        (self.data / "before.txt").touch()
        self.build()

    def test_new_files_move_from_memory_to_the_index(self):
        for n in range(60):
            (self.data / f"copied {n}.txt").touch()
        os.replace(self.data / "copied 7.txt", self.data / "renamed seven.txt")
        self.assertTrue(self.wait(lambda: self.index._count('name : "copied"') >= 20))
        self.assertTrue(self.wait(lambda: len(self.index.live) <= 20 and not self.index.storing))
        for query, name in (("copied 12", "copied 12.txt"), ("copied 59", "copied 59.txt"), ("before", "before.txt"),
                            ("renamed seven", "renamed seven.txt"), ("enamed", "renamed seven.txt")):
            self.assertEqual(self.names(query), [name], query)

    def test_a_file_written_again_is_listed_once(self):
        for turn in range(2):
            for n in range(60):
                (self.data / f"copied {n}.txt.part").touch()
                os.replace(self.data / f"copied {n}.txt.part", self.data / f"copied {n}.txt")
            self.assertTrue(self.wait(lambda: self.names("copied 59") == ["copied 59.txt"]))
            self.assertTrue(self.wait(lambda: len(self.index.live) <= 20 and not self.index.storing))
        self.assertEqual(self.names("copied 12"), ["copied 12.txt"])

    def test_a_name_that_is_not_utf8_does_not_block_the_others(self):
        open(os.fsencode(self.data) + b"/caf\xe9.txt", "w").close()
        for n in range(60):
            (self.data / f"copied {n}.txt").touch()
        self.assertTrue(self.wait(lambda: self.names("copied 59") == ["copied 59.txt"]))
        self.assertTrue(self.wait(lambda: len(self.index.live) <= 20 and not self.index.storing))

    def test_the_search_answers_while_the_index_is_written(self):
        with self.index.writing:
            self.assertEqual(self.names("before"), ["before.txt"])


class MovedFolders(FileIndexCase):
    def rows(self, text):
        db = sqlite3.connect(files_index.DB)
        try:
            db.execute("INSERT INTO f(f) VALUES('integrity-check')")
            db.execute("INSERT INTO t(t, rank) VALUES('integrity-check', 1)")
            return db.execute("SELECT count(*) FROM f WHERE path LIKE ?", (f"%{text}%",)).fetchone()[0]
        finally:
            db.close()

    def test_a_moved_folder_leaves_the_index(self):
        for folder in ("old", "old/sub", "older"):
            (self.data / folder).mkdir()
            (self.data / folder / "plan.txt").touch()
        self.build()
        self.assertEqual(self.rows("/old"), 6)
        os.replace(self.data / "old", self.data / "moved")
        self.assertTrue(self.wait(lambda: self.rows("/old") == 2))
        self.assertEqual(len(self.names("plan")), 3)

    def test_a_folder_that_comes_back_is_found(self):
        (self.data / "box").mkdir()
        (self.data / "box/plan.txt").touch()
        self.build()
        os.replace(self.data / "box", self.data / "away")
        os.replace(self.data / "away", self.data / "box")
        self.assertTrue(self.wait(lambda: not self.index.gone and not self.index.storing))
        self.assertEqual(self.names("plan"), ["plan.txt"])


class UnityProjects(FileIndexCase):
    def test_the_caches_unity_writes_are_not_listed(self):
        for folder in ("game/ProjectSettings", "game/Assets", "game/Library", "Library"):
            (self.data / folder).mkdir(parents=True)
            (self.data / folder / "plan.txt").touch()
        self.build()
        (self.data / "game/Temp").mkdir()
        (self.data / "game/Temp/plan.txt").touch()
        (self.data / "last.txt").touch()
        self.assertTrue(self.wait(lambda: self.names("last")))
        self.assertEqual(sorted(os.path.dirname(r["path"]) for r in self.index.search("plan")),
                         [str(self.data / f) for f in ("Library", "game/Assets", "game/ProjectSettings")])


class BusyDisk(FileIndexCase):
    def test_the_search_does_not_wait_for_a_busy_disk(self):
        for n in range(40):
            (self.data / f"plan {n}.txt").touch()
        self.build()
        with mock.patch.object(files_index, "changed_or_gone", side_effect=lambda path: time.sleep(1)):
            start = time.monotonic()
            self.assertEqual(len(self.names("plan")), 12)
            self.assertLess(time.monotonic() - start, 0.6)

    def test_a_deleted_file_is_not_shown(self):
        (self.data / "plan.txt").touch()
        self.build()
        (self.data / "plan.txt").unlink()
        self.assertEqual(self.names("plan"), [])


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
