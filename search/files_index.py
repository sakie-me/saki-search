# Copyright (C) 2026 SAKIΞ (https://sakie.me)
# SPDX-License-Identifier: GPL-3.0-only
# Additional terms (credits, name of modified versions): see NOTICE
"""Index file and folder names (SQLite FTS5), never contents; ignore accents and case."""
import bisect
import ctypes
import json
import ctypes.util
import fcntl
import fnmatch
import struct
import os
import re
import sqlite3
import threading
import time
import unicodedata
from datetime import datetime
from pathlib import Path
from urllib.parse import unquote
from xml.etree import ElementTree

import meta
import typo
import settings
from lang import CODE, mine, number, tr

DB = Path.home() / ".cache/saki/files.db"
BUILT_WITH = DB.with_suffix(".settings.json")

# inotify: changes are seen live, between two full scans.
IN_CREATE, IN_MOVED_TO, IN_DELETE, IN_MOVED_FROM = 0x100, 0x80, 0x200, 0x40
IN_ISDIR, IN_Q_OVERFLOW, IN_ONLYDIR, IN_IGNORED = 0x40000000, 0x4000, 0x01000000, 0x8000
WATCH_MASK = IN_CREATE | IN_MOVED_TO | IN_DELETE | IN_MOVED_FROM | IN_ONLYDIR
# Names cut in 3-letter pieces, to match inside a word; rebuilt after every change to `f` (about 3 s).
TRIGRAM_SQL = ("CREATE VIRTUAL TABLE IF NOT EXISTS t USING fts5(c0, content='f_content', "
               "content_rowid='id', tokenize='trigram')")
FULL_SCAN_EVERY = 6 * 3600   # the watcher keeps the index current in between

KINDS = {
    "image": "jpg jpeg png webp gif bmp tif tiff heic avif svg psd xcf kra raw cr2 nef dng",
    "video": "mp4 mkv webm mov avi m4v wmv flv",
    "audio": "mp3 flac wav ogg opus m4a aac aiff",
    "document": "pdf doc docx odt txt md rtf xls xlsx ods ppt pptx odp epub",
    "archive": "zip rar 7z tar gz xz zst",
}
EXT_KIND = {ext: kind for kind, exts in KINDS.items() for ext in exts.split()}
# Boost the matching files, but are not required.
KIND_WORDS = mine({
    "fr": {"image": "image images photo photos picture capture captures",
           "video": "video videos film films clip clips",
           "audio": "audio son sons musique musiques morceau morceaux",
           "document": "document documents doc docs texte textes note notes",
           "archive": "archive archives",
           "folder": "dossier dossiers repertoire folder"},
    "en": {"image": "image images picture pictures photo photos pic pics screenshot screenshots",
           "video": "video videos film films movie movies clip clips",
           "audio": "audio sound sounds music song songs track tracks",
           "document": "document documents doc docs text texts note notes",
           "archive": "archive archives",
           "folder": "folder folders directory directories"}})
CONCEPTS = {w: kind for kind, words in KIND_WORDS.items() for w in words.split()}


def norm(text):
    text = unicodedata.normalize("NFKD", text)
    text = "".join(c for c in text if not unicodedata.combining(c))
    text = re.sub(r"([a-z])([A-Z])", r"\1 \2", text)
    text = re.sub(r"([A-Za-z])(\d)|(\d)([A-Za-z])", lambda m: " ".join(g for g in m.groups() if g), text)
    return " ".join(re.findall(r"[a-z0-9]+", text.lower()))


def glued_singles(query):
    """Return the one-character pieces of a typed word ("mp3" -> "3"), matched whole: "3"* is slow."""
    out = set()
    for token in query.split():
        pieces = norm(token).split()
        if len(pieces) > 1:
            out.update(p for p in pieces if len(p) == 1)
    return out


# Above this, ranking every match is slow: taken unranked, plus the best by name.
RANK_AT_MOST = 20000


def stem(word):
    """Cut the plural for prefix search: 'images' -> 'image', 'jeux' -> 'jeu'."""
    if len(word) > 3 and word[-1] in "sx":
        return word[:-1]
    return word


class FileIndex:
    def __init__(self):
        self.lock = threading.Lock()
        self.building = False
        self.built_at = 0.0
        self.conf = settings.load()
        self.live = {}           # path -> row, seen by the watcher since the last scan
        self.metacache = meta.MetaCache()
        self.choices = None
        self.no_tier = False     # index built before the "mine / prog" split
        self._allowed_conf, self._dir_ok = None, {}
        self.libc = ctypes.CDLL(ctypes.util.find_library("c"), use_errno=True)
        self.ifd = self.libc.inotify_init1(0)
        self.wd_path = {}
        self.path_wd = {}
        self._mend()
        threading.Thread(target=self._watch_loop, daemon=True).start()
        threading.Thread(target=self._watch_existing, daemon=True).start()

    def _mend(self):
        """Let SQLite replay its journal after a crash: read-only openings may not do it."""
        if not DB.exists():
            return
        try:
            db = sqlite3.connect(DB, timeout=10)
            try:
                db.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchall()
            finally:
                db.close()
        except sqlite3.Error:
            pass

    def scan_at_start(self):
        threading.Thread(target=self._scan_at_start, daemon=True).start()

    def _scan_at_start(self):
        """Scan in the background, about 40 s; called by the service only."""
        self.refresh(max_age=0)

    def _watch_existing(self):
        """Watch the folders of the index already on disk."""
        if not DB.exists():
            return
        db = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
        try:
            folders = [r[0] for r in db.execute("SELECT path FROM f WHERE isdir = 1")]
        finally:
            db.close()
        for folder in self.conf["roots"] + folders:
            self._add_watch(folder)

    @staticmethod
    def _scope(conf):
        return {"roots": conf["roots"], "forbidden": conf["forbidden"], "ignored": conf["ignored"],
                "files": conf["sources"].get("files", True), "language": CODE}

    def apply_settings(self, conf):
        """Filter the results at once, and rebuild the index if what may be indexed changed."""
        self.conf = conf
        try:
            built = json.loads(BUILT_WITH.read_text())
        except (OSError, ValueError):
            built = None
        new = self._scope(conf)
        if built == new:
            self.refresh()
            return
        same_rest = built and all(built.get(k) == new[k] for k in ("ignored", "files", "language"))
        if same_rest and not self.building:
            added = [f for f in new["forbidden"] if f not in built["forbidden"]]
            removed = [f for f in built["forbidden"] if f not in new["forbidden"]]
            gone = [r for r in built["roots"] if r not in new["roots"]]
            plugged = [r for r in new["roots"] if r not in built["roots"]]
            threading.Thread(target=self._update_forbidden,
                             args=(added + gone, removed + plugged, new, set(gone)),
                             daemon=True).start()
        else:
            self.refresh(max_age=0)

    def _update_forbidden(self, added, removed, scope, unplugged=()):
        """Forget newly forbidden folders or unplugged disks, index newly allowed ones."""
        # Walk before taking the lock: the search needs it at every key press.
        fresh, walked = [], []
        cached = self.metacache.load()
        for folder in sorted(removed):   # Parents first: they bring their subfolders.
            if folder in walked or not os.path.isdir(folder) or self._forbidden(folder):
                continue
            root = self._root_of(folder)
            parent = os.path.dirname(folder)
            walked.append(folder)
            if folder != root:
                fresh.append((norm(os.path.basename(folder)),
                              norm(parent.replace(root, os.path.basename(root), 1)), "folder",
                              "", folder, parent.count("/") - root.count("/"), 1, tier_of(folder)))
            for name, dirs, kind, path, depth, isdir in self._walk(self.conf, [(root, folder)], walked):
                fresh.append((name, dirs, kind, self._meta_words(path, kind, isdir, cached),
                              path, depth, isdir, tier_of(path)))
        with self.lock:
            db = sqlite3.connect(DB, timeout=30)
            try:
                for folder in added:
                    db.execute("DELETE FROM f WHERE path = ? OR substr(path, 1, ?) = ?",
                               (folder, len(folder) + 1, folder + "/"))
                    for path in [p for p in list(self.path_wd) if p == folder or p.startswith(folder + "/")]:
                        self.libc.inotify_rm_watch(self.ifd, self.path_wd.pop(path))
                    self.live = {p: r for p, r in self.live.items()
                                 if not (p == folder or p.startswith(folder + "/"))}
                    if folder not in unplugged:   # A disk back later keeps its photo tags.
                        self.metacache.forget(folder)
                for folder in [f for f in removed if f in walked]:
                    # A disk plugged back may still have old rows.
                    db.execute("DELETE FROM f WHERE path = ? OR substr(path, 1, ?) = ?",
                               (folder, len(folder) + 1, folder + "/"))
                db.executemany("INSERT INTO f VALUES (?,?,?,?,?,?,?,?)", fresh)
                for w in walked:
                    self._add_watch(w)
                db.execute(TRIGRAM_SQL)
                db.execute("INSERT INTO t(t) VALUES('rebuild')")
                db.commit()
                BUILT_WITH.write_text(json.dumps(scope))
            finally:
                db.close()
        if removed:
            self._read_metadata()

    def _allowed(self, path):
        """Return False for anything the settings exclude, even if still indexed; cached per folder."""
        if self.conf is not self._allowed_conf:
            self._allowed_conf, self._dir_ok = self.conf, {}
        parent, name = os.path.split(path)
        ok = self._dir_ok.get(parent)
        if ok is None:
            ok = self._dir_ok[parent] = self._allowed_uncached(parent)
        if not ok:
            return path in self.conf["roots"] and not self._forbidden(path)
        return not self._ignored(name) and path not in self.conf["forbidden"]

    def _allowed_uncached(self, path):
        if self._forbidden(path):
            return False
        root = self._root_of(path)
        if root not in self.conf["roots"]:
            return False
        rel = path[len(root):].strip("/")
        return not any(self._ignored(part) for part in rel.split("/") if part)

    def refresh(self, max_age=FULL_SCAN_EVERY):
        """Rebuild the index in the background if it is older than max_age seconds."""
        if self.building:
            return
        age = time.time() - (DB.stat().st_mtime if DB.exists() else 0)
        if age < max_age:
            return
        self.building = True
        threading.Thread(target=self._build, daemon=True).start()

    def _build(self):
        try:
            os.nice(10)
        except OSError:
            pass
        # One build at a time across processes: two writing the same file corrupt the index.
        lock = open(DB.with_suffix(".lock"), "w")
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            lock.close()
            self.building = False
            return
        try:
            started = time.time()
            self.conf = conf = settings.load()
            walked = []
            tmp = DB.with_suffix(".new")
            DB.parent.mkdir(parents=True, exist_ok=True)
            tmp.unlink(missing_ok=True)
            db = sqlite3.connect(tmp)
            db.execute("PRAGMA journal_mode=OFF")
            db.execute("PRAGMA synchronous=OFF")
            db.execute("CREATE VIRTUAL TABLE f USING fts5(name, dirs, kind, meta, path UNINDEXED, "
                       "depth UNINDEXED, isdir UNINDEXED, tier, prefix='2 3')")
            if conf["sources"].get("files", True):
                cached = self.metacache.load()
                rows = []
                for name, dirs, kind, path, depth, isdir in self._walk(conf, walked=walked):
                    rows.append((name, dirs, kind, self._meta_words(path, kind, isdir, cached),
                                 path, depth, isdir, tier_of(path)))
                    if len(rows) >= 20000:
                        db.executemany("INSERT INTO f VALUES (?,?,?,?,?,?,?,?)", rows)
                        rows.clear()
                db.executemany("INSERT INTO f VALUES (?,?,?,?,?,?,?,?)", rows)
            db.execute("INSERT INTO f(f) VALUES('optimize')")
            db.execute(TRIGRAM_SQL)
            db.execute("INSERT INTO t(t) VALUES('rebuild')")
            db.commit()
            db.close()
            with self.lock:
                # Companion files of the old index must not be read against the new one.
                for extra in ("-wal", "-shm"):
                    Path(str(DB) + extra).unlink(missing_ok=True)
                os.replace(tmp, DB)
                BUILT_WITH.write_text(json.dumps(self._scope(conf)))
                self.live = {p: r for p, r in self.live.items() if r[-1] >= started}
            self.built_at = time.time()
            self.no_tier = False
            for folder in conf["roots"] + walked:
                self._add_watch(folder)
            self._read_metadata()
        finally:
            self.building = False
            lock.close()

    def _ignored(self, name):
        patterns = self.conf["ignored"]
        return name.startswith(".") or any(
            fnmatch.fnmatch(name, p) if any(c in p for c in "*?[") else name == p for p in patterns)

    def allowed_path(self, path):
        """Tell whether a path is under a searched disk and outside forbidden folders."""
        path = os.path.realpath(path)
        return not self._forbidden(path) and any(path == r or path.startswith(r + "/") for r in self.conf["roots"])

    def _forbidden(self, path):
        return any(path == f or path.startswith(f + "/") for f in self.conf["forbidden"])

    def _root_of(self, path):
        best = ""
        for r in self.conf["roots"]:
            if (path == r or path.startswith(r + "/")) and len(r) > len(best):
                best = r
        return best or os.path.dirname(path)

    def _walk(self, conf, starts=None, walked=None):
        """Yield the index rows; starts = (root, folder) pairs, default = every root."""
        forbidden = conf["forbidden"]
        ignored = self._ignored
        seen = set()
        for root, start in (starts or [(r, r) for r in conf["roots"]]):
            if any(root == f or root.startswith(f + "/") for f in forbidden):
                continue
            base_depth = root.count("/")
            stack = [start]
            while stack:
                folder = stack.pop()
                try:
                    st = os.stat(folder)
                    key = (st.st_dev, st.st_ino)
                    if key in seen:          # Bind mounts and links: index once.
                        continue
                    seen.add(key)
                    if walked is not None:   # Before reading: a file added meanwhile is seen by one or the other.
                        self._add_watch(folder)
                    entries = list(os.scandir(folder))
                    if walked is not None:
                        walked.append(folder)
                except OSError:
                    continue
                dirs_words = norm(folder.replace(root, os.path.basename(root), 1))
                depth = folder.count("/") - base_depth
                for e in entries:
                    if ignored(e.name):
                        continue
                    try:
                        e.name.encode()
                    except UnicodeEncodeError:   # Not UTF-8: SQLite refuses the row, and the whole scan with it.
                        continue
                    try:
                        is_dir = e.is_dir(follow_symlinks=False)
                    except OSError:
                        continue
                    if is_dir:
                        if any(e.path == f or e.path.startswith(f + "/") for f in forbidden):
                            continue
                        stack.append(e.path)
                        kind = "folder"
                    else:
                        ext = e.name.rsplit(".", 1)[-1].lower() if "." in e.name else ""
                        kind = EXT_KIND.get(ext, "")
                    yield (norm(e.name), dirs_words, kind, e.path, depth, 1 if is_dir else 0)

    @staticmethod
    def _meta_words(path, kind, isdir, cached):
        """Return the words of the 'meta' column: cached metadata, else format and date."""
        if isdir:
            return ""
        try:
            mtime = os.stat(path, follow_symlinks=False).st_mtime
        except OSError:
            return ""
        hit = cached.get(path)
        if hit and hit[0] == mtime:
            return norm(hit[1])
        ext = path.rsplit(".", 1)[-1].lower() if "." in os.path.basename(path) else ""
        return norm(f"{ext} {meta.date_words(mtime)}")

    def _read_metadata(self):
        """Read the tags of images and music not yet cached, into the live index."""
        cached = self.metacache.load()
        db = sqlite3.connect(DB, timeout=30)
        try:
            db.execute("PRAGMA journal_mode=WAL")
            todo = []
            for rowid, path, kind in db.execute(
                    "SELECT rowid, path, kind FROM f WHERE kind IN ('image', 'audio')"):
                try:
                    mtime = os.path.getmtime(path)
                except OSError:
                    continue
                hit = cached.get(path)
                if not hit or hit[0] != mtime:
                    todo.append((rowid, path, kind, mtime))
            batch, updates = [], []
            for rowid, path, kind, mtime in todo:
                words = meta.extract(path, kind, mtime)
                batch.append((path, mtime, words))
                updates.append((norm(words), rowid))
                if len(batch) >= 500:
                    self.metacache.save(batch)
                    db.executemany("UPDATE f SET meta = ? WHERE rowid = ?", updates)
                    db.commit()
                    batch, updates = [], []
            if batch:
                self.metacache.save(batch)
                db.executemany("UPDATE f SET meta = ? WHERE rowid = ?", updates)
                db.commit()
        finally:
            db.close()

    def _add_watch(self, folder):
        if folder in self.path_wd:
            return
        wd = self.libc.inotify_add_watch(self.ifd, os.fsencode(folder), WATCH_MASK)
        if wd >= 0:
            self.wd_path[wd] = folder
            self.path_wd[folder] = wd

    def _watch_loop(self):
        header = struct.calcsize("iIII")
        while True:
            try:
                data = os.read(self.ifd, 1 << 16)
            except OSError:
                time.sleep(1)
                continue
            pos = 0
            while pos + header <= len(data):
                wd, mask, _cookie, size = struct.unpack_from("iIII", data, pos)
                name = os.fsdecode(data[pos + header:pos + header + size].rstrip(b"\0"))
                pos += header + size
                if mask & IN_Q_OVERFLOW:
                    self.refresh(max_age=0)
                    continue
                if mask & IN_IGNORED:
                    folder = self.wd_path.pop(wd, None)
                    self.path_wd.pop(folder, None)
                    continue
                folder = self.wd_path.get(wd)
                if not folder or not name:
                    continue
                path = os.path.join(folder, name)
                try:
                    self._on_event(path, name, mask)
                except Exception:
                    pass   # A vanished file must never stop the watcher.

    def _on_event(self, path, name, mask):
        if mask & (IN_DELETE | IN_MOVED_FROM):
            with self.lock:
                for p in [p for p in self.live if p == path or p.startswith(path + "/")]:
                    del self.live[p]
            if mask & IN_ISDIR:   # A new folder may take this name: it needs its own watch.
                for p in [p for p in list(self.path_wd) if p == path or p.startswith(path + "/")]:
                    self.path_wd.pop(p, None)
            return   # Rows of the main index are checked at search time.
        if self._ignored(name) or self._forbidden(path):
            return
        root = self._root_of(path)
        parent = os.path.dirname(path)
        is_dir = bool(mask & IN_ISDIR)
        rows = []
        if is_dir:
            rows.append((norm(name), norm(parent.replace(root, os.path.basename(root), 1)), "folder",
                         path, parent.count("/") - root.count("/"), 1))
            found = [path]
            rows += list(self._walk(self.conf, [(root, path)], found))
            for folder in found:
                self._add_watch(folder)
        else:
            ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
            rows.append((norm(name), norm(parent.replace(root, os.path.basename(root), 1)),
                         EXT_KIND.get(ext, ""), path, parent.count("/") - root.count("/"), 0))
        now = time.time()
        # Tags are read before the lock: a large folder must not freeze the search.
        ready = [(*r, norm(meta.extract(r[3], r[2], changed_at(r[3]) or now) if r[2] in ("image", "audio") and not r[5] else ""), now)
                 for r in rows]
        with self.lock:
            for r in ready:
                self.live[r[3]] = r

    def _query(self, hard, kinds, synonyms, tier="mine", cols="{name dirs meta}", limit=400, exact=frozenset()):
        """Return the rows holding every word of `hard`; tier = "mine" or "prog", filtered before the 400 cut."""
        if hard:
            parts = []
            for w in hard:
                alts = [w] + [stem(norm(s)) for s in synonyms.get(w, [])]
                parts.append("(" + " OR ".join(cols + (' : "%s"' if a in exact else ' : "%s"*') % a
                                               for a in alts if a) + ")")
            match = " AND ".join(parts)
        else:
            match = " OR ".join('kind : "%s"' % k for k in kinds)
        match = "(" + match + ") AND tier : " + tier
        self._last_match = match
        with self.lock:
            db = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
            try:
                if self.no_tier:
                    match = match.rsplit(" AND tier : ", 1)[0]
                many = False
                if hard:
                    n = db.execute("SELECT count(*) FROM f WHERE f MATCH ?", (match,)).fetchone()[0]
                    self._counted = (match, n)
                    many = n > RANK_AT_MOST
                rows = db.execute(
                    "SELECT name, dirs, kind, path, depth, isdir, meta FROM f WHERE f MATCH ? "
                    + ("" if many else "ORDER BY bm25(f, 10.0, 2.0, 1.0, 3.0) ") + "LIMIT ?",
                    (match, limit)).fetchall()
                if hard and len(rows) == limit and cols != "{name}":
                    # The best by name may be past the 400 cut.
                    name_match = match.replace("{name dirs meta} :", "{name} :")
                    have = {r[3] for r in rows}
                    rows += [r for r in db.execute(
                        "SELECT name, dirs, kind, path, depth, isdir, meta FROM f WHERE f MATCH ? "
                        "ORDER BY bm25(f, 10.0, 2.0, 1.0, 3.0) LIMIT 400", (name_match,)).fetchall()
                        if r[3] not in have]
            except sqlite3.OperationalError:
                rows = []
                retry = (not self.no_tier
                         and "tier" not in [c[1] for c in db.execute("PRAGMA table_info(f)")])
            else:
                retry = False
            finally:
                db.close()
            live = list(self.live.values())
        if retry:
            self.no_tier = True
            return self._query(hard, kinds, synonyms, tier, exact=exact)
        if self.no_tier and tier == "prog":
            return []
        seen = {r[3] for r in rows}
        wanted = [[" " + a for a in [w] + [stem(norm(s)) for s in synonyms.get(w, [])] if a] for w in hard]
        for r in live:
            if r[3] in seen or (not self.no_tier and tier_of(r[3]) != tier):
                continue
            text = f" {r[0]} | {r[1]} | {r[6]}"
            if hard and all(any(a in text for a in alts) for alts in wanted):
                rows.append(r[:7])
            elif not hard and r[2] in kinds:
                rows.append(r[:7])
        return [r for r in rows if os.path.lexists(r[3]) and self._allowed(r[3])]

    def _inner(self, hard, seen, tier="mine"):
        """Return the rows with every word inside a word of the name ("shot" in Screenshot), 3 letters or more."""
        if not hard or min(len(w) for w in hard) < 3:
            return []
        match = " AND ".join('"%s"' % w.replace('"', "") for w in hard)
        with self.lock:
            db = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
            try:
                rows = db.execute(
                    "SELECT f.name, f.dirs, f.kind, f.path, f.depth, f.isdir, f.meta FROM t "
                    "JOIN f ON f.rowid = t.rowid WHERE t MATCH ? LIMIT 200", (match,)).fetchall()
            except sqlite3.OperationalError:
                rows = []
            finally:
                db.close()
            live = list(self.live.values())
        rows += [r[:7] for r in live if all(w in r[0].replace(" ", "") for w in hard)]
        out, have = [], set(seen)
        for r in rows:
            if (r[3] not in have and (self.no_tier or tier_of(r[3]) == tier)
                    and os.path.lexists(r[3]) and self._allowed(r[3])):
                have.add(r[3])
                out.append(r)
        return out

    def _score(self, row, hard, kinds, synonyms):
        name, dirs, kind, path, depth, isdir = row[:6]
        meta_words = row[6].split() if len(row) > 6 and row[6] else []
        name_words = name.split()
        score = 0
        for w in hard:
            alts = [w] + [stem(norm(s)) for s in synonyms.get(w, [])]
            if any(a in name_words or a + "s" in name_words for a in alts):
                score += 40
            elif any(a in meta_words for a in alts):
                score += 35
            elif any(n.startswith(a) for n in name_words for a in alts):
                score += 30
            elif any(m.startswith(a) for m in meta_words for a in alts):
                score += 15
            else:
                score += 10
        if hard and " ".join(hard) == " ".join(stem(n) for n in name_words):
            score += 30
        if kind in kinds:
            score += 50
        return score - 3 * depth

    def _personal(self, scored, hard):
        """Rank files made or used lately above copies, technical files and installed programs."""
        def copy_key(r):
            # Same name in a same-named folder = copies; in different folders = distinct.
            return (r[0], r[5], os.path.basename(os.path.dirname(r[3])).lower())
        counts = {}
        for _s, r in scored:
            counts[copy_key(r)] = counts.get(copy_key(r), 0) + 1
        opened = recently_opened()
        now = time.time()
        out, shown = [], set()
        for score, r in scored:
            name, path, isdir = r[0], r[3], r[5]
            key = copy_key(r)
            if counts[key] >= 3:
                if key in shown:
                    continue
                shown.add(key)
                score -= 30
            if TECH_DIRS & set(path.split("/")):
                score -= 40
            ext = path.rsplit(".", 1)[-1].lower() if "." in os.path.basename(path) else ""
            if not isdir and ext in TECH_EXT:
                score -= 40
            seen = opened.get(path, 0)
            try:
                changed = os.path.getmtime(path)
            except OSError:
                changed = 0
            in_name = not hard or any(n.startswith(w) for w in hard for n in name.split())
            weight = 1.0 if in_name else 0.3
            if now - seen < 90 * 86400:
                score += 30 * weight
            if now - changed < 30 * 86400:
                score += 15 * weight
            out.append((score, r))
        return out

    def _vocabulary(self):
        """Load the words used to correct typos, again after each rebuild."""
        try:
            stamp = DB.stat().st_mtime
        except OSError:
            return {}, []
        if getattr(self, "_voc_stamp", None) != stamp:
            db = sqlite3.connect(f"file:{DB}?mode=ro", uri=True, timeout=10)
            try:
                db.execute("CREATE VIRTUAL TABLE temp.v USING fts5vocab(main, f, row)")
                rows = db.execute("SELECT term, doc FROM temp.v").fetchall()
            finally:
                db.close()
            by_letter = {}
            for term, doc in rows:
                if len(term) >= 3 and not term.isdigit():
                    by_letter.setdefault(term[0], []).append((term, doc))
            self._voc = (by_letter, sorted(t for t, _ in rows))
            self._voc_stamp = stamp
        return self._voc

    def _corrected(self, words, typed):
        """Return the words with likely typos fixed, None if nothing needed fixing."""
        by_letter, terms = self._vocabulary()
        originals = {stem(t): t for t in typed}
        out, changed = [], False
        for w in words:
            i = bisect.bisect_left(terms, w)
            if i < len(terms) and terms[i].startswith(w):
                out.append(w)
                continue
            fix = typo.correct(originals.get(w, w), by_letter.get(w[0], []))
            out.append(fix or w)
            changed |= bool(fix)
        return out if changed else None

    def search(self, query, limit=12, _as_names=False, prog_limit=4):
        """Search; limit, prog_limit = rows shown per section, "more" on a row = how many more can be shown."""
        self._counted = None
        try:
            out = self._search(query, limit, _as_names)
            if _as_names:
                return out
            return out + self._programs(query, out, prog_limit)
        except sqlite3.OperationalError:
            return []
        except sqlite3.DatabaseError:
            self._repair()
            return []

    def _repair(self):
        if self.building:
            return
        print("files index: damaged, rebuilding", flush=True)
        with self.lock:
            for extra in ("", "-wal", "-shm"):
                Path(str(DB) + extra).unlink(missing_ok=True)
        self.refresh(max_age=0)

    def _programs(self, query, mine, show=4):
        """Return files inside games and programs: a short last section, with the total ("4 of 1193")."""
        conf = self.conf
        synonyms = {stem(norm(k)): [norm(v) for v in (vs if isinstance(vs, list) else [vs])]
                    for k, vs in conf.get("synonyms", {}).items()}
        words = [stem(w) for w in norm(query).split()]
        if any(w in FINAL_WORDS or w in RECENT_WORDS for w in words) or self.no_tier or not DB.exists():
            return []
        words = [w for w in words if w not in FILLER_WORDS]
        hard = [w for w in words if w not in CONCEPT_STEMS]
        kinds = {CONCEPT_STEMS[w] for w in words if w in CONCEPT_STEMS}
        if not (hard or kinds) or (hard and max(len(w) for w in hard) < 2):
            return []
        # By name only: ranking by folder and date is slow here (250 ms).
        rows = self._query(hard, kinds, synonyms, "prog", cols="{name}", limit=100,
                           exact=glued_singles(query))
        match = self._last_match
        rows += self._inner(hard, {r[3] for r in rows}, "prog")
        if not rows:
            return []
        total = len(rows) if len(rows) < 100 else self._count(match)
        scored = sorted(((self._score(r, hard, kinds, synonyms), r) for r in rows),
                        key=lambda t: (-t[0], -t[1][5], len(t[1][3])))
        have = {m["path"] for m in mine}
        rest = [self._result(r, "", program=True) for _s, r in scored if r[3] not in have]
        shown = rest[:show]
        section = tr("In games and programs") + "|" + tr("{n} of {total}", n=len(shown), total=number(max(total, len(shown))))
        return [dict(x, section=section, more=len(rest) - len(shown), left=max(total, len(rest)) - len(shown))
                for x in shown]

    def _count(self, match):
        """Count the matches, without ranking them."""
        counted = getattr(self, "_counted", None)
        if counted and counted[0] == match:
            return counted[1]
        with self.lock:
            db = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
            try:
                return db.execute("SELECT count(*) FROM f WHERE f MATCH ?", (match,)).fetchone()[0]
            except sqlite3.OperationalError:
                return 0
            finally:
                db.close()

    def _result(self, r, section, guess=False, program=False):
        home = str(Path.home())
        kind, path, isdir = r[2], r[3], r[5]
        where = os.path.dirname(path)
        if where == home or where.startswith(home + "/"):
            where = "~" + where[len(home):]
        for media in settings.MEDIA:
            where = where.removeprefix(media)
        return {
            "path": path,
            "name": os.path.basename(path),
            # ~/Images, DISK/Projects/Website...
            "where": where,
            "dir": bool(isdir),
            "kind": kind,
            "section": section,
            "guess": guess,         # a typo read otherwise, or a word left out
            "program": program,
        }

    def _search(self, query, limit=12, _as_names=False):
        """Return dicts, each with a 'section' title; _as_names = look in names only."""
        conf = self.conf
        synonyms = {stem(norm(k)): [norm(v) for v in (vs if isinstance(vs, list) else [vs])]
                    for k, vs in conf.get("synonyms", {}).items()}
        words = [stem(w) for w in norm(query).split()]
        typed = list(words)
        intent = None
        # "final" or "last version" = the one approved file; "recent" alone = a list.
        if any(w in FINAL_WORDS for w in words) or ("version" in words and any(w in RECENT_WORDS for w in words)):
            intent = "final"
        elif any(w in RECENT_WORDS for w in words):
            intent = "recent"
        words = [w for w in words if w not in FINAL_WORDS and w not in RECENT_WORDS and w not in FILLER_WORDS]
        if _as_names or not words:
            words, intent = typed, None
        hard = [w for w in words if _as_names or w not in CONCEPT_STEMS]
        kinds = set() if _as_names else {CONCEPT_STEMS[w] for w in words if w in CONCEPT_STEMS}
        by_name = self.search(query, 6, _as_names=True) if (not _as_names and not hard and kinds
                                                         and intent is None) else []
        if not (hard or kinds) or (hard and max(len(w) for w in hard) < 2) or not DB.exists():
            return []

        exact = glued_singles(query)
        rows = self._query(hard, kinds, synonyms, exact=exact)
        cut, main_match = len(rows) >= 400, self._last_match
        inner = self._inner(hard, {r[3] for r in rows})
        inner_paths = {r[3] for r in inner}
        rows += inner
        partial = fixed = False
        if not rows and hard:
            corrected = self._corrected(hard, norm(query).split())
            if corrected:
                rows = self._query(corrected, kinds, synonyms, exact=exact)
                if rows:
                    hard, fixed = corrected, True
        if not rows and len(hard) >= 2:
            for skip in sorted(range(len(hard)), key=lambda i: len(hard[i])):
                rest = [w for i, w in enumerate(hard) if i != skip]
                if max(len(w) for w in rest) >= 3:
                    rows = self._query(rest, kinds, synonyms, exact=exact)
                    if rows:
                        hard, partial = rest, True
                        break
        if not rows:
            return by_name

        scored = [(self._score(r, hard, kinds, synonyms) - (1000 if r[3] in inner_paths else 0), r)
                  for r in rows]
        scored = self._personal(scored, hard)
        if self.choices:
            scored = [(sc + self.choices.boost(query, "file:" + r[3]), r) for sc, r in scored]
        section = (tr("Partial matches") if partial
                   else tr("Read as “{words}”", words=" ".join(hard)) if fixed else tr("Files and folders"))
        guess = partial or fixed

        if intent == "recent":
            opened = recently_opened()
            def touched(r):
                try:
                    return max(os.path.getmtime(r[3]), opened.get(r[3], 0))
                except OSError:
                    return 0
            scored.sort(key=lambda t: (-touched(t[1]), -t[0]))
            section = tr("Most recent")
        elif intent == "final":
            files = [t for t in scored if not t[1][5]]
            marked = [t for t in files if is_validated(t[1][3])]
            named = [t for t in files if FINAL_NAME.search(t[1][0])]
            if marked:
                pick, section = marked, tr("Approved version")
            elif named:
                pick, section = named, tr("Named as the final version")
            else:
                pick, section = files, tr("No version marked as approved: the most recent one")
            if not pick:
                return []
            pick.sort(key=lambda t: -changed_at(t[1][3]))
            best = pick[0][1][3]
            stem_path = os.path.splitext(best)[0]
            scored = [t for t in files if os.path.splitext(t[1][3])[0] == stem_path]
            scored.sort(key=lambda t: t[1][3] != best)
        else:
            scored.sort(key=lambda t: (-t[0], -t[1][5], len(t[1][3])))

        cut_list = intent is None and not guess and len(scored) > limit and not by_name and not _as_names
        if cut_list:
            total = len(scored) if not cut else self._count(main_match) + len(inner)
            section += "|" + tr("{n} of {total}", n=limit, total=number(max(total, len(scored))))
        out = [self._result(r, section, guess) for _score, r in scored[:limit]]
        if cut_list:
            # more = rows ready to show, left = rows beyond the shown ones.
            left = max(total, len(scored)) - limit
            out = [dict(r, more=len(scored) - limit, left=left) for r in out]
        if by_name:
            label = tr(" and ").join(tr(KIND_LABELS.get(k, k)) for k in sorted(kinds))
            seen = {r["path"] for r in by_name}
            out = by_name + [dict(r, section=tr("All: {kinds}", kinds=label)) for r in out if r["path"] not in seen]
        return out


KIND_LABELS = {"image": "images", "video": "videos", "audio": "sounds and music", "document": "documents",
               "archive": "archives", "folder": "folders"}


# Words that say which version, in stemmed form: never searched in names.
RECENT_WORDS = mine({"fr": {"recent", "recente", "dernier", "derniere", "latest", "last", "nouveau", "nouvelle",
                            "new", "newest", "actuel", "actuelle"},
                     "en": {"recent", "latest", "last", "newest"}})      # not "new": New York
FINAL_WORDS = mine({"fr": {"final", "finale", "valide", "validee", "definitif", "definitive", "officiel",
                           "officielle", "approuve", "approuvee"},
                    "en": {"final", "approved", "validated", "definitive", "official"}})
FILLER_WORDS = mine({"fr": {"version", "la", "le", "les", "de", "du", "des", "mon", "ma", "mes", "the", "of", "my"},
                     "en": {"version", "the", "of", "my", "a", "an"}})
CONCEPT_STEMS = {stem(w): k for w, k in CONCEPTS.items()}
FINAL_NAME = re.compile(r"\b(final|finale|valide|validee|definitif|def|ok|officiel|approved|validated|official)\b")
# Made for programs (game engines, builds, caches).
TECH_EXT = set("meta mat prefab asset controller anim overrideController physicMaterial shader "
               "shadergraph cginc hlsl compute dll so o a pyc class lock import cache tmp bak "
               "unity3d assetbundle uasset umap pdb".lower().split())
TECH_DIRS = {"steamapps", "SteamLibrary", "Program Files", "Program Files (x86)", "Windows",
             "AppData", "ProgramData", "$WINDOWS.~BT"}
PROGRAM_DIRS = TECH_DIRS | {"node_modules", "site-packages", "dist-packages", "__pycache__", "Lutris",
                            "android-sdk", "android-ndk"}   # SDKs: thousands of tiny icons
PROGRAM_PREFIXES = tuple(str(Path.home()) + p for p in
                         ("/Unity/Hub/", "/Android/Sdk/", "/go/pkg/", "/.local/share/Steam/", "/.steam/"))
# Can be installed anywhere: a folder such as "2022.3.22f1/Editor", about 30,000 files each.
UNITY_EDITOR = re.compile(r"/\d+\.\d+\.\d+[abfp]\d+/Editor(/|$)")
# Unity's own folders beside ProjectSettings; Assets/ is not one of them.
UNITY_INTERNAL = {"Library", "Packages", "Temp", "Logs", "obj"}
_unity_project = {}


def tier_of(path):
    """Return "prog" for a file inside a game or a program, else "mine"."""
    if path.startswith(PROGRAM_PREFIXES) or UNITY_EDITOR.search(path):
        return "prog"
    parts = path.split("/")
    if PROGRAM_DIRS.intersection(parts):
        return "prog"
    for i, part in enumerate(parts):
        if part in UNITY_INTERNAL and i > 1:
            project = "/".join(parts[:i])
            if project not in _unity_project:
                _unity_project[project] = os.path.isdir(project + "/ProjectSettings")
            if _unity_project[project]:
                return "prog"
    return "mine"


TAG_ATTR = "user.xdg.tags"   # written by Dolphin (KFileMetaData)


def is_validated(path):
    try:
        tags = os.getxattr(path, TAG_ATTR).decode("utf-8", "ignore")
    except OSError:
        return False
    return any(stem(norm(t)) in FINAL_WORDS for t in tags.split(","))


def changed_at(path):
    """Return the last change of a file, 0 if it cannot be read (a broken link)."""
    try:
        return os.path.getmtime(path)
    except OSError:
        return 0


_opened_cache = (0.0, {})


def _gtk_recent():
    found = {}
    try:
        for mark in ElementTree.parse(Path.home() / ".local/share/recently-used.xbel").iter("bookmark"):
            href = mark.get("href", "")
            if href.startswith("file://"):
                found[unquote(href[7:])] = datetime.fromisoformat(mark.get("visited")).timestamp()
    except (OSError, ElementTree.ParseError, TypeError, ValueError):
        pass
    return found


def recently_opened():
    """Return path -> last opening, from KDE's database or the GTK recent list."""
    global _opened_cache
    if time.time() - _opened_cache[0] < 30:
        return _opened_cache[1]
    found = {}
    dbfile = Path.home() / ".local/share/kactivitymanagerd/resources/database"
    try:
        if not dbfile.exists():
            found = _gtk_recent()
        db = sqlite3.connect(f"file:{dbfile}?mode=ro", uri=True)
        for res, when in db.execute("SELECT targettedResource, lastUpdate FROM ResourceScoreCache"):
            res = res[7:] if res.startswith("file://") else res
            found[res] = max(found.get(res, 0), when or 0)
        db.close()
    except sqlite3.Error:
        pass
    _opened_cache = (time.time(), found)
    return found
