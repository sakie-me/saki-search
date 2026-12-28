# Copyright (C) 2026 SAKIΞ (https://sakie.me)
# SPDX-License-Identifier: GPL-3.0-only
# Additional terms (credits, name of modified versions): see NOTICE
"""Load the settings (~/.config/saki/search.json), written by the settings window."""
import json
import os
from pathlib import Path

PATH = Path.home() / ".config/saki/search.json"
# /run/media/<user> on most systems, /media/<user> on Debian and Ubuntu.
MEDIA = tuple(f"{base}/{os.environ.get('USER', '')}/" for base in ("/run/media", "/media"))
DEFAULT_SOURCES = {"apps": True, "windows": True, "settings": True, "files": True,
                   "tabs": True, "bookmarks": True,
                   "content": True,   # text inside files
                   "history": False,
                   # Private tabs are never in the files the search reads.
                   "private": False,
                   "ocr_pdf": True,
                   # Read only in ocr_folders.
                   "ocr_images": False}


def load():
    try:
        conf = json.loads(PATH.read_text())
    except (OSError, ValueError):
        conf = {}
    sources = {**DEFAULT_SOURCES, **conf.get("sources", {})}
    return {
        "sources": sources,
        "roots": roots(conf.get("disks", "all")),
        "forbidden": [os.path.realpath(os.path.expanduser(p)) for p in conf.get("forbidden", [])],
        "ignored": list(conf.get("ignored_names", [])),
        "synonyms": dict(conf.get("synonyms", {})),
        # Only these folders: a whole disk can take hours.
        "ocr_folders": [os.path.realpath(os.path.expanduser(p)) for p in conf.get("ocr_images_folders", [])],
    }


def stamp():
    """Return what load() depends on, without touching the disks to search."""
    try:
        written = PATH.stat().st_mtime_ns
    except OSError:
        written = 0
    try:
        return written, Path("/proc/self/mounts").read_text(errors="replace")
    except OSError:
        return written, ""


def roots(value):
    """Return the folders to search; 'all' = home + every disk mounted by this account."""
    if isinstance(value, list):
        return [os.path.realpath(os.path.expanduser(p)) for p in value]
    found = [str(Path.home())]
    bases = (*MEDIA, "/mnt/")
    # Reads the mount table: listing an unplugged auto-mount point (autofs) blocks ~15 s.
    mounted = {}
    try:
        with open("/proc/self/mounts") as table:
            for line in table:
                _dev, target, fstype = line.split()[:3]
                target = target.replace("\\040", " ")
                mounted.setdefault(target, set()).add(fstype)
    except OSError:
        pass
    for target, types in sorted(mounted.items()):
        if os.path.dirname(target) + "/" in bases and types - {"autofs"} and os.access(target, os.R_OK):
            found.append(target)
    return found
