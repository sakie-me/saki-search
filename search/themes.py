# Copyright (C) 2026 SAKIΞ (https://sakie.me)
# SPDX-License-Identifier: GPL-3.0-only
# Additional terms (credits, name of modified versions): see NOTICE
"""Give the colours of both windows; "theme" in search.json is the chosen one."""
import json

from settings import PATH

ROLES = ("bg", "raised", "hover", "current", "selected", "selection",   # Surfaces.
         "line", "lineSoft", "off",                                     # Strokes, never text.
         "text", "label", "secondary", "muted", "placeholder", "accent")
# "muted" is the least readable text: never for something that must be read.
THEMES = {
    "ink":   dict(zip(ROLES, ("#0A0A0A", "#141212", "#121010", "#1A1414", "#2A1C1D", "#5A2427",
                              "#353333", "#2A2727", "#3A3737",
                              "#FBFAFA", "#C9C4C4", "#8A8585", "#5E5A5A", "#4A4747", "#E07A7A"))),
    "night": dict(zip(ROLES, ("#0B0E13", "#131822", "#11161E", "#151D2B", "#1A2639", "#2B4263",
                              "#283040", "#212938", "#364054",
                              "#E8ECF2", "#BEC6D2", "#8A93A3", "#687183", "#4F586A", "#9CB6DB"))),
    "amber": dict(zip(ROLES, ("#100E0B", "#1A1611", "#17140F", "#211A10", "#302413", "#5C431D",
                              "#352E25", "#2B251D", "#43392D",
                              "#F3EBDD", "#CEC3B2", "#978D7D", "#766B5C", "#5C5244", "#E3B46E"))),
    "paper": dict(zip(ROLES, ("#F3F0E9", "#E9E5DB", "#ECE8DF", "#EFE0DB", "#EBD9D5", "#E2B9B5",
                              "#D6D0C5", "#DBD5CA", "#BFB8AC",
                              "#1B1A19", "#3A3733", "#625D57", "#857F77", "#958E84", "#A3282C"))),
}
DEFAULT = "ink"
LIGHT = {"paper"}


def saved():
    try:
        name = json.loads(PATH.read_text()).get("theme")
    except (OSError, ValueError, AttributeError):
        name = None
    return name if isinstance(name, str) and name in THEMES else DEFAULT


def colors(name):
    """Return every role of a theme, its name, and whether its background is light."""
    return {**THEMES[name], "name": name, "light": name in LIGHT}
