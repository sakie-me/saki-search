# Copyright (C) 2026 SAKIΞ (https://sakie.me)
# SPDX-License-Identifier: GPL-3.0-only
# Additional terms (credits, name of modified versions): see NOTICE
"""Search inside files with Recoll; its index stays in CONFDIR, never in ~/.recoll."""

import errno
import html
import os
import re
import socket
from pathlib import Path

import files_index
import settings

CONFDIR = Path.home() / ".cache" / "saki" / "recoll"

# Content never read, even when the name is indexed.
SECRET_NAMES = [".env", ".env.*", "*.key", "*.pem", "id_*", "*.kdbx", "*.kdb", "*.p12", "*.pfx",
                "*.gpg", "*.asc", "*.keystore", "*.jks", "credentials*", "secrets*", "*.ovpn"]
# Unity's caches.
INTERNAL_NAMES = ["Library", "Temp", "Logs", "obj"]
# Same rule as files_index.UNITY_EDITOR.
UNITY_EDITOR_GLOB = "/[0-9]*.[0-9]*.[0-9]*[abfp][0-9]*/Editor"
OCR_SCRIPT = Path(__file__).resolve().parent / "saki_ocr.py"
OCR_IMAGE_TYPES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
                   ".tif": "image/tiff", ".tiff": "image/tiff", ".webp": "image/webp", ".bmp": "image/bmp"}
MEDIA_SUFFIXES = (".jpg .jpeg .png .gif .webp .bmp .tif .tiff .heic .avif .svg .ico .psd .xcf .kra "
                  ".mp3 .flac .wav .ogg .opus .m4a .aac .mp4 .mkv .webm .mov .avi .wmv "
                  ".zip .7z .rar .tar .gz .xz .zst .iso .exe .dll .so .bin .pak .unity3d .bundle")
# Text files written by Unity, and bitmap fonts: numbers, over 80 % of an index with Unity projects.
DATA_SUFFIXES = (".anim .mat .asset .meta .prefab .unity .controller .overridecontroller .mask .shader "
                 ".lighting .physicmaterial .bdf")


RESOLVER_SOCKETS = ["/run/systemd/resolve/io.systemd.Resolve", "/run/dbus/system_bus_socket",
                    "/run/avahi-daemon/socket", "/run/nscd/socket"]


def _only_loopback():
    """Tell whether only the loopback interface exists: systemd may skip PrivateNetwork with only a log line."""
    try:
        with open("/proc/self/net/dev") as f:
            names = [line.split(":")[0].strip() for line in f.readlines()[2:]]
    except OSError:
        return False
    return names == ["lo"]


def _own_namespace():
    """Tell whether this process is outside the kernel's first user namespace (PROC_USER_INIT_INO)."""
    try:
        return os.readlink("/proc/self/ns/user") != "user:[4026531837]"
    except OSError:
        return False


def network_blocked():
    """Return True only if the network is unreachable; connecting a UDP socket sends nothing."""
    if not _own_namespace() or not _only_loopback():
        return False
    # InaccessiblePaths leaves a mode-000 node: reachable means writable.
    for sock in RESOLVER_SOCKETS:
        if os.access(sock, os.W_OK):
            return False
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    except OSError:
        return True
    try:
        s.connect(("9.9.9.9", 53))
    except OSError as e:
        return e.errno in (errno.ENETUNREACH, errno.EHOSTUNREACH, errno.EPERM, errno.EACCES)
    finally:
        s.close()
    return False


_db = {"conn": None, "opened": 0.0}


def _connect():
    """Open the index, again every 30 s to see what the indexer added."""
    import time
    from recoll import recoll
    now = time.monotonic()
    if _db["conn"] is None or now - _db["opened"] > 30:
        if _db["conn"] is not None:
            try:
                _db["conn"].close()
            except Exception:
                pass
        _db["conn"] = recoll.connect(confdir=str(CONFDIR))
        _db["opened"] = now
    return _db["conn"]


def _passage(marked, before=12):
    """Return plain text, starting just before the word found."""
    head, tag, rest = marked.partition("<span")      # Recoll marks the match in HTML.
    def plain(t):
        return " ".join(html.unescape(re.sub(r"<[^>]+>", "", t)).split(" ")) if t else ""
    head, rest = plain(head), plain(tag + rest)
    if tag and len(head) > before:
        head = head[-before:].partition(" ")[2]
    return " ".join((head + rest).split()).lstrip(" -*#.,;:")


def search(query, limit=5):
    """Return [{path, name, snippet}], the files whose text holds every typed word, without Recoll's syntax."""
    words = [w for w in re.findall(r"[\w']+", query) if len(w) >= 3]
    if not words or not (CONFDIR / "xapiandb").exists():
        return []
    try:
        q = _connect().query()
        # To Recoll, a capital letter means "this exact form", and AND is an operator.
        q.execute(" ".join(words).lower(), stemming=1)
        out = []
        # Mail attachments and archives, skipped, can fill the top of the list.
        for _ in range(min(q.rowcount, 300)):
            doc = q.fetchone()
            url = getattr(doc, "url", "") or ""
            if not url.startswith("file://") or getattr(doc, "ipath", ""):
                continue
            path = url[len("file://"):]
            snippet = ""
            try:
                parts = q.getsnippets(doc, maxoccs=1, ctxwords=6)
                if parts:
                    snippet = parts[0][2]
            except Exception:
                pass
            snippet = _passage(snippet)
            if not snippet:
                continue
            out.append({"path": path, "name": os.path.basename(path), "snippet": snippet})
            if len(out) >= limit:
                break
        return out
    except Exception:
        _db["conn"] = None
        return []


def _quote(items):
    return " ".join('"%s"' % i.replace('"', '') for i in items)


def _as_pattern(path):
    """Return a forbidden folder as a Recoll pattern: "?" replaces the characters that would break it."""
    return re.sub(r'[\[\]\\"*\n]', "?", path)


def _default_no_content():
    """Return the endings indexed by name only (binaries, logs...), from Recoll's sample config."""
    try:
        text = Path("/usr/share/recoll/examples/recoll.conf").read_text(errors="replace")
        m = re.search(r"^noContentSuffixes\s*=\s*((?:.*\\\n)*.*)$", text, re.M)
        return " ".join(m.group(1).replace("\\\n", " ").split()) if m else ""
    except OSError:
        return ""


def _ocr_languages():
    """Return the installed OCR languages: Tesseract reads nothing if one is missing."""
    folders = [Path("/usr/share/tessdata"), Path("/usr/share/tesseract/tessdata"),
               *Path("/usr/share/tesseract-ocr").glob("*/tessdata")]
    return "+".join(l for l in ("fra", "eng") if any((d / f"{l}.traineddata").exists() for d in folders)) or "eng"


def write_config(conf=None):
    """Write recoll.conf: the disks and exclusions of the search, plus the secrets."""
    conf = conf or settings.load()
    src = conf["sources"]
    CONFDIR.mkdir(parents=True, exist_ok=True)
    os.chmod(CONFDIR, 0o700)
    skipped_paths = [_as_pattern(f) for f in conf["forbidden"]] + [p.rstrip("/") for p in files_index.PROGRAM_PREFIXES]
    # In Recoll's patterns "*" stops at "/": one pattern per depth.
    skipped_paths += [root + "/*" * depth + UNITY_EDITOR_GLOB for root in conf["roots"] for depth in range(6)]
    # Recoll needs the main list in full ("=", not "+=") to apply a folder's: the default is copied in.
    ocr_folders = [f for f in conf.get("ocr_folders", []) if os.path.isdir(f)] \
        if src.get("content", True) and src.get("ocr_images", False) else []
    ocr_images = bool(ocr_folders)
    # Recoll reads its main folders even when they are in skippedPaths.
    roots = [r for r in conf["roots"] if not any(r == f or r.startswith(f + "/") for f in conf["forbidden"])]
    base = _default_no_content() + " " + DATA_SUFFIXES
    media = MEDIA_SUFFIXES
    media_ocr = " ".join(x for x in MEDIA_SUFFIXES.split() if x not in OCR_IMAGE_TYPES)
    names = [".*"] + conf["ignored"] + sorted(files_index.PROGRAM_DIRS) + INTERNAL_NAMES + SECRET_NAMES
    lines = [
        "# Written by Saki search (content_index.py): edit search.json instead.",
        "topdirs = " + _quote(roots),
        "skippedPaths = " + _quote(skipped_paths + [str(CONFDIR)]),
        "skippedNames+ = " + _quote(names),
        "noContentSuffixes = " + base + " " + media,
        "indexallfilenames = 0",
        "followLinks = 0",
        "loglevel = 2",
        "logfilename = stderr",
        "idxflushmb = 50",
        "noaspell = 1",
    ]
    if src.get("ocr_pdf", True) or ocr_images:
        lines += ["ocrprogs = tesseract", "tesseractlang = " + _ocr_languages()]
    if src.get("ocr_pdf", True):
        lines += ["pdfocr = 1"]
    # Recoll's own image handlers need extra Perl/Python packages.
    mimeconf = CONFDIR / "mimeconf"
    if ocr_images:
        types = sorted(set(OCR_IMAGE_TYPES.values()))
        mimeconf.write_text("# Written by Saki search (content_index.py).\n[index]\n" + "".join(
            f"{t} = exec \"{OCR_SCRIPT}\";mimetype=text/plain;charset=utf-8\n" for t in types))
    else:
        mimeconf.unlink(missing_ok=True)
    for folder in ocr_folders:          # Last: everything after a section belongs to it.
        lines += ["[%s]" % folder, "noContentSuffixes = " + base + " " + media_ocr]
    tmp = CONFDIR / "recoll.conf.new"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write("\n".join(lines) + "\n")
    os.replace(tmp, CONFDIR / "recoll.conf")


if __name__ == "__main__":
    # Check the network, write recoll.conf, then become recollindex (saki-content-index.service).
    import sys
    import time
    if sys.argv[1:] == ["--check"]:
        sys.exit(0 if network_blocked() else 1)
    if not network_blocked():
        sys.exit("Network reachable: content indexing refused (it must run without network).")
    try:
        import recoll  # noqa: F401
    except ImportError:
        sys.exit(print("Recoll's Python module is missing: file contents are not indexed.", file=sys.stderr))
    # Waits here: recollindex -w ignores the order to stop while it waits.
    time.sleep(float(sys.argv[1]) if len(sys.argv) > 1 else 60)
    # After the wait: a disk mounted a little after login keeps its index.
    write_config()
    # One process: a separate ExecStartPre does not share the network namespace.
    os.execv("/usr/bin/recollindex", ["recollindex", "-m", "-D", "-x", "-w", "0", "-c", str(CONFDIR)])
