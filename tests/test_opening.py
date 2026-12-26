# Copyright (C) 2026 SAKIΞ (https://sakie.me)
# SPDX-License-Identifier: GPL-3.0-only
# Additional terms (credits, name of modified versions): see NOTICE
"""Test how picks are opened, on fictional apps and files."""
import unittest
from unittest import mock

from sandbox import HOME

APPS = HOME / ".local/share/applications"
APPS.mkdir()
(APPS / "editor.desktop").write_text(
    "[Desktop Entry]\nType=Application\nName=Editor\nExec=true\nMimeType=text/plain;\n")
(APPS / "org.example.Drawing.desktop").write_text(
    "[Desktop Entry]\nType=Application\nName=Drawing\nExec=true\nStartupWMClass=canvas\n")
(HOME / ".config/mimeapps.list").write_text("[Default Applications]\ntext/plain=editor.desktop\n")

import bubble  # noqa: E402
import system  # noqa: E402


class AppNames(unittest.TestCase):
    def launched(self, target):
        with mock.patch.object(bubble, "_spawn") as spawn:
            bubble.launch("app", target)
        return spawn.call_args[0][0]

    def test_an_app_file_may_hold_spaces_and_signs(self):
        for name in ("Space Game 2.desktop", "Bob's Game (demo).desktop", "org.example.Drawing.desktop"):
            self.assertEqual(self.launched(name), ["gtk-launch", name])

    def test_a_path_or_an_option_is_refused(self):
        for name in ("../editor.desktop", "/usr/bin/true", "--version", "a\nb.desktop", ""):
            with self.assertRaises(bubble.Refused, msg=name):
                self.launched(name)


class CanOpen(unittest.TestCase):
    def test_a_text_file_without_extension_has_an_app(self):
        file = HOME / "LICENSE"
        file.write_text("Some text.\n")
        self.assertTrue(system.can_open(str(file)))

    def test_an_unknown_file_still_has_none(self):
        file = HOME / "blob"
        file.write_bytes(bytes(range(256)))
        self.assertFalse(system.can_open(str(file)))
        self.assertFalse(system.can_open(str(HOME / "gone")))


class WindowOfApp(unittest.TestCase):
    def test_the_window_class_is_read_whatever_the_case_of_the_app_file(self):
        self.addCleanup(system.set_windows, "null")
        system.set_windows('[{"id": "0_{1}", "title": "Sketch", "desktop": "", "cls": "canvas", "name": "canvas"}]')
        self.assertEqual(system.window_of_app("org.example.Drawing.desktop"), "0_{1}")
