# Copyright (C) 2026 SAKIΞ (https://sakie.me)
# SPDX-License-Identifier: GPL-3.0-only
# Additional terms (credits, name of modified versions): see NOTICE
"""Translate the texts, written in English in the code, with langs/<code>.json."""
import json
import os
from pathlib import Path

LANGS = Path(__file__).resolve().with_name("langs")


def _pick():
    """Return the desktop's languages, best first (LANGUAGE, else LANG), none after English."""
    env = os.environ
    main = env.get("LC_ALL") or env.get("LC_MESSAGES") or env.get("LANG") or ""
    wanted = [main] if main.split(".")[0] in ("C", "POSIX") else [*env.get("LANGUAGE", "").split(":"), main]
    tags = []
    for tag in (w.split(".")[0].split("@")[0] for w in wanted):
        code = tag.split("_")[0]
        if code == "en":
            break
        if code.isalpha() and code not in ("C", "POSIX"):
            tags += [t for t in dict.fromkeys((tag, code)) if t not in tags]
    return tags


TAGS = _pick()      # also for the desktop's own settings pages
CODE = next((t for t in TAGS if (LANGS / f"{t}.json").exists()), "en")
try:
    TEXTS = json.loads((LANGS / f"{CODE}.json").read_text()) if CODE != "en" else {}
except (OSError, ValueError):
    CODE, TEXTS = "en", {}


def tr(text, **values):
    """Translate a text and fill its {blanks}."""
    text = TEXTS.get(text, text)
    for name, value in values.items():
        text = text.replace("{" + name + "}", str(value))
    return text


def local(texts, key):
    """Return the translated value of a desktop file or a KDE description: "Name[fr]", else "Name"."""
    return next((texts[f"{key}[{t}]"] for t in TAGS if texts.get(f"{key}[{t}]")), texts.get(key, ""))


def mine(by_language):
    """Return the part of {"en": ..., "fr": ...} for the interface language, else English."""
    return by_language.get(CODE, by_language["en"])


def number(n):
    """Write a number as in the system's country: "168 358" or "168,358"."""
    from PyQt6.QtCore import QLocale       # The installer runs before PyQt6 is there.
    return QLocale.system().toString(int(n))


def decimal_mark():
    from PyQt6.QtCore import QLocale
    return QLocale.system().decimalPoint()
