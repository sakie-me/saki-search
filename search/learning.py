# Copyright (C) 2026 SAKIΞ (https://sakie.me)
# SPDX-License-Identifier: GPL-3.0-only
# Additional terms (credits, name of modified versions): see NOTICE
"""Move what was picked for a typed text to the top next time (~/.local/share/saki/choices.json)."""
import json
import time
import unicodedata
from pathlib import Path

PATH = Path.home() / ".local/share/saki/choices.json"
PER_PICK = 45      # two picks beat a close rival, one does not reorder everything
MAX_BOOST = 180
CORRECTION_WINDOW = 90   # seconds; a different pick this soon = the first was a mistake


def key(query):
    text = unicodedata.normalize("NFKD", query or "")
    text = "".join(c for c in text if not unicodedata.combining(c)).lower()
    return " ".join(text.split())


class Choices:
    def __init__(self):
        self.data = {}
        self.load()

    def load(self):
        try:
            self.data = json.loads(PATH.read_text())
        except (OSError, ValueError):
            self.data = {}

    def remember(self, query, target):
        q = key(query)
        if len(q) < 2 or not target:
            return []
        now = time.time()
        slips = []
        for stored, picks in self.data.items():
            if not (stored.startswith(q) or q.startswith(stored)):
                continue
            for other, (count, when) in list(picks.items()):
                if other != target and now - when < CORRECTION_WINDOW:
                    slips.append(other)
                    if count <= 1:
                        del picks[other]
                    else:
                        picks[other] = (count - 1, when)
        self.data = {k: v for k, v in self.data.items() if v}
        picks = self.data.setdefault(q, {})
        count, _ = picks.get(target, (0, 0))
        picks[target] = (count + 1, now)
        PATH.parent.mkdir(parents=True, exist_ok=True)
        PATH.write_text(json.dumps(self.data, ensure_ascii=False))
        return slips

    def boost(self, query, target):
        """Return the boost of a target, picks on close queries included ("ko", "kon", "kons")."""
        q = key(query)
        if len(q) < 2:
            return 0
        total = 0
        for stored, picks in list(self.data.items()):   # Also read by the search thread.
            if target in picks and (stored.startswith(q) or q.startswith(stored)):
                total += PER_PICK * picks[target][0]
        return min(total, MAX_BOOST)


class Shortcuts:
    """Remember the shortcuts already used: the search shows only the others."""
    PATH = PATH.with_name("shortcuts.json")
    ALL = ("reveal", "close", "quit")

    def __init__(self):
        try:
            used = json.loads(self.PATH.read_text())
        except (OSError, ValueError):
            used = []
        self.used = {k for k in used if k in self.ALL} if isinstance(used, list) else set()

    def unused(self):
        return [k for k in self.ALL if k not in self.used]

    def use(self, name):
        """Record a shortcut; return True on its first use."""
        if name in self.used or name not in self.ALL:
            return False
        self.used.add(name)
        try:
            self.PATH.parent.mkdir(parents=True, exist_ok=True)
            self.PATH.write_text(json.dumps(sorted(self.used)))
        except OSError:
            pass
        return True
