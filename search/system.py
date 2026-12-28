# Copyright (C) 2026 SAKIΞ (https://sakie.me)
# SPDX-License-Identifier: GPL-3.0-only
# Additional terms (credits, name of modified versions): see NOTICE
"""Choose which open windows, system actions and clipboard entries are shown, in which order."""
import json
import os
import signal
import threading
import time
import re
import unicodedata

import gi

gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib  # noqa: E402

import bubble  # noqa: E402
import desktop  # noqa: E402
from lang import tr  # noqa: E402


def notify(title, text):
    """Show a notification, for what the search cannot say in its own window."""
    try:
        bubble.call("org.freedesktop.Notifications", "/org/freedesktop/Notifications",
                    "org.freedesktop.Notifications", "Notify",
                    GLib.Variant("(susssasa{sv}i)", ("Saki Search", 0, "system-search", title, text, [],
                                                     {"desktop-entry": GLib.Variant("s", "saki-search-settings")}, 0)))
    except GLib.Error:
        pass


def can_open(path):
    """Tell whether an app opens this file: without one, the desktop does nothing."""
    if os.path.isdir(path):
        return True
    kind, uncertain = Gio.content_type_guess(path, None)
    if uncertain and os.path.isfile(path):   # No telling extension: look at the start of the file.
        try:
            with open(path, "rb") as f:
                kind, _uncertain = Gio.content_type_guess(path, f.read(4096))
        except OSError:
            pass
    return Gio.AppInfo.get_default_for_type(kind, False) is not None


# id, label, icon, words people type for it (no accents)
ACTIONS = [
    ("lock", "Lock", "system-lock-screen", "lock screen"),
    ("suspend", "Sleep", "system-suspend", "sleep suspend standby"),
    ("reboot", "Restart…", "system-reboot", "restart reboot"),
    ("shutdown", "Shut down…", "system-shutdown", "shutdown shut down power off turn off"),
    ("logout", "Log out…", "system-log-out", "logout log out sign out signout"),
    ("silence", "Total silence", "notifications-disabled",
     "silence silent mute quiet do not disturb dnd notifications focus"),
    ("clipboard", "Clipboard", "edit-paste", "clipboard history copy paste"),
]


def _norm(text):
    text = unicodedata.normalize("NFKD", text or "")
    return "".join(c for c in text if not unicodedata.combining(c)).lower()


def _installed_app(key):
    """Return the name and icon of an installed app, None if there is no such app."""
    try:
        app = Gio.DesktopAppInfo.new(key + ".desktop") if key else None
    except TypeError:   # No such desktop file (a bare class name).
        app = None
    if not app:
        return None
    icon = app.get_icon()
    return app.get_name(), icon.to_string() if icon else key


# Apps of the open windows, kept: a busy disk must not delay the window.
_window_apps = {}


def reload_window_apps():
    """Read again the name and icon of the apps already seen."""
    for key in list(_window_apps):
        _window_apps[key] = _installed_app(key)


def _app_from(desktop_file, resource_class, resource_name):
    key = desktop_file or resource_class or ""
    if key not in _window_apps:
        _window_apps[key] = _installed_app(key)
    if _window_apps[key]:
        return _window_apps[key]
    name = resource_name or key or tr("Other")
    return name[:1].upper() + name[1:], key or "window"


# Pushed by the desktop on every change; None until the first push.
_pushed = None


def set_windows(text):
    global _pushed
    try:
        _pushed = json.loads(text)
    except ValueError:
        pass


def _windows():
    """Return the open windows, the most recently used last."""
    if desktop.PUSHED and _pushed is not None:
        return _pushed
    return desktop.list_windows()


def _details(window):
    known = next((w for w in _windows() if w["id"] == window), {})
    return known if known.get("pid") else desktop.details(window)


# Matches the end of the title in Firefox, Chrome, Chromium and Edge.
PRIVATE_TITLE = re.compile(r"(?:\s[—–-]\s|^)[^—–]*?(navigation priv[ée]e|private browsing|incognito|"
                           r"inprivate|privates surfen|navegaci[óo]n privada|navigazione anonima)"
                           r"[^—–]*$", re.I)   # only the last part, the browser's own suffix


def windows(private=False):
    """List the windows by app then title; private browsing ones only with private=True."""
    out = []
    for w in _windows():
        match_id, title = w["id"], w["title"]
        if not private and PRIVATE_TITLE.search(title):
            continue
        name, icon = _app_from(w["desktop"], w["cls"], w["name"])
        name = re.sub(r"\s*\(/[^)]*\)\s*$", "", name)   # "Chatgpt (/home/…/Codex)"
        # "Documents — Dolphin"
        for sep in (" — ", " – ", " - "):
            head, found, tail = title.rpartition(sep)
            if found and head and _norm(name) in _norm(tail):
                title = head
                break
        out.append({"id": match_id, "title": title or name, "app": name, "icon": icon})
    out.sort(key=lambda w: (_norm(w["app"]), _norm(w["title"])))
    return out


def windows_matching(query, private=False):
    """List the windows whose title or app name holds every typed word, accents and case ignored."""
    words = _norm(query).split()
    if not words:
        return []
    return [w for w in windows(private) if all(x in _norm(w["title"] + " " + w["app"]) for x in words)]


def window_of_app(app_id):
    """Return the app's most recently used window, or "", by desktop file then window class."""
    key = app_id.lower().removesuffix(".desktop")
    keys = {key, key.rsplit(".", 1)[-1]}
    try:
        info = Gio.DesktopAppInfo.new(app_id.removesuffix(".desktop") + ".desktop")
        if info and info.get_startup_wm_class():
            keys.add(info.get_startup_wm_class().lower())
    except TypeError:
        pass
    found = ""
    for w in _windows():
        desktop_id = (w.get("desktop") or "").lower().removesuffix(".desktop")
        if desktop_id == key or (not desktop_id and (w.get("cls") or "").lower() in keys):
            found = w["id"]
    return found


def default_browser():
    """Return the desktop id of the default browser ("firefox"), or ""."""
    info = Gio.AppInfo.get_default_for_type("x-scheme-handler/https", False)
    return (info.get_id() or "").removesuffix(".desktop") if info else ""


def raise_browser(app_id, title=""):
    """Raise the browser after a tab was picked: Wayland may not let it do so itself."""
    key = app_id.lower().removesuffix(".desktop")
    want = " ".join(_norm(title).split())
    best = window_of_app(key)
    if want:
        for w in _windows():
            if (w.get("desktop") or "").lower().removesuffix(".desktop") != key:
                continue
            caption = _details(w["id"]).get("title", "")
            if want in " ".join(_norm(caption).split()):   # split() also cuts at non-breaking spaces.
                best = w["id"]
                break
    if best:
        activate_window(best)


def activate_window(window):
    desktop.activate(window)


def _app_key(w):
    """Return the desktop file of a window, or its class if there is none (ChatGPT)."""
    return (w.get("desktop") or w.get("cls") or "").lower().removesuffix(".desktop")


def close_windows(match_id="", whole_app=False, desktop_id="", quit_app=False):
    """Close windows (Ctrl+W); quit_app (Ctrl+Q) also sends SIGTERM once none is left, never by force."""
    known = {w["id"]: _details(w["id"]) for w in _windows()}
    if desktop_id:
        key = desktop_id.lower().removesuffix(".desktop")
        targets = {i for i, w in known.items() if _app_key(w) == key}
    elif whole_app or quit_app:
        key = _app_key(known.get(match_id) or _details(match_id))
        targets = {i for i, w in known.items() if key and _app_key(w) == key} or {match_id}
    else:
        targets = {match_id}
    pids = {known[i].get("pid") for i in targets if i in known} - {None, 0}
    desktop.close(targets)
    if quit_app and pids:
        threading.Thread(target=_quit_when_hidden, args=(pids,), daemon=True).start()


NEVER_QUIT = desktop.NEVER_QUIT | {"Xwayland", "Xorg", "systemd", "dbus-daemon", "dbus-broker",
                                   "xdg-desktop-por", "pipewire", "wireplumber"}


def _may_quit(pid):
    if pid in (os.getpid(), os.getppid(), 1):
        return False
    try:
        with open(f"/proc/{pid}/comm") as f:
            name = f.read().strip()
        with open(f"/proc/{pid}/cmdline", "rb") as f:
            cmd = f.read().decode(errors="replace")
    except OSError:
        return False
    return name not in NEVER_QUIT and "saki-search" not in cmd


def _quit_when_hidden(pids, wait=2.5):
    time.sleep(wait)
    still_open = {_details(w["id"]).get("pid") for w in _windows()}
    for pid in pids:
        if pid not in still_open and _may_quit(pid):
            try:
                os.kill(pid, signal.SIGTERM)
            except OSError:
                pass


_silent = False


def opening():
    """Read the silent mode before the window opens: Plasma silences notifications under a full screen window."""
    global _silent
    _silent = desktop.silent()


def actions(query=""):
    """List the actions: all for an empty field, else those whose words start with what is typed."""
    words = _norm(query).split()
    out = []
    for aid, label, icon, keys in ACTIONS:
        if aid not in desktop.ACTIONS:
            continue
        label, keys = tr(label), tr(keys)
        hay = (_norm(label) + " " + keys).split()
        if all(any(h.startswith(w) for h in hay) for w in words):
            if aid == "silence" and _silent:
                label, icon = tr("Turn notifications back on"), "notifications"
            # Strong = each word is most of a keyword; weak = only its start ("logo" < logout), after the files.
            strong = all(any(h.startswith(w) and len(w) >= 0.75 * len(h) for h in hay) for w in words)
            out.append({"id": aid, "label": label, "icon": icon, "strong": strong or not words})
    return out


def run_action(aid):
    try:
        if aid == "silence":
            desktop.toggle_silence()
        elif aid == "suspend":
            bubble.launch("suspend", "")
        else:
            desktop.run(aid)
    except GLib.Error:
        pass


def clipboard(query=""):
    """List the clipboard history, newest first, filtered by what is typed."""
    try:
        items = desktop.clipboard()
    except GLib.Error:
        return []
    words = _norm(query).split()
    out = []
    for i, text in enumerate(items):
        flat = " ".join(text.split())
        if all(w in _norm(flat) for w in words):
            out.append({"index": i, "text": flat[:300], "full": text})
    return out[:30]


def copy_clip(text):
    try:
        desktop.copy(text)
    except GLib.Error:
        pass
