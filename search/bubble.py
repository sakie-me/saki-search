# Copyright (C) 2026 SAKIΞ (https://sakie.me)
# SPDX-License-Identifier: GPL-3.0-only
# Additional terms (credits, name of modified versions): see NOTICE
"""Leave the network-less bubble, only here: launch() a pick, call() a listed D-Bus request."""

import os
import re
import subprocess

import gi

gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib  # noqa: E402

from desktop_rules import DBUS_ALLOWED, opening, reveal_command, settings_command, wrong_arguments  # noqa: E402


class Refused(Exception):
    pass


def check_call(dest, iface, method, args=()):
    for name, allowed_iface, methods in DBUS_ALLOWED:
        same = dest.startswith(name[:-1]) if name.endswith("*") else dest == name
        if same and iface == allowed_iface and method in methods:
            if why := wrong_arguments(method, args):
                raise Refused(why)
            return
    raise Refused(f"D-Bus {dest} {iface}.{method} is not in the closed list")


def call(dest, path, iface, method, args=None, reply=None, quick=False):
    """Send a D-Bus request, refused if not in the closed list; quick = 0.1 s at most, starts nothing."""
    try:
        check_call(dest, iface, method, args.unpack() if args is not None else ())
    except Refused as e:
        raise GLib.Error(str(e))
    return Gio.bus_get_sync(Gio.BusType.SESSION, None).call_sync(
        dest, path, iface, method, args, reply and GLib.VariantType(reply),
        Gio.DBusCallFlags.NO_AUTO_START if quick else Gio.DBusCallFlags.NONE, 100 if quick else 2000, None)


def _spawn(argv):
    # KillMode=process: the app outlives the launcher.
    subprocess.Popen(["systemd-run", "--user", "--collect", "--quiet", "-p", "KillMode=process", *argv],
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)


def warn_cannot_start():
    """Show, from another process, the notice that the search is about to stop."""
    try:
        subprocess.run(["systemd-run", "--user", "--collect", "--quiet", "--unit=saki-search-warning", "/usr/bin/python3",
                        os.path.join(os.path.dirname(os.path.realpath(__file__)), "../searchsettings/cannot_start.py")],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5)
    except (OSError, subprocess.SubprocessError):
        pass


def launch(kind, target):
    """Open what was picked; called only from the window's Enter and click handling."""
    opening(call)
    if kind == "app":
        if not re.fullmatch(r"[^-/\0-\x1f][^/\0-\x1f]*", target):
            raise Refused(f"app id {target!r}")
        _spawn(["gtk-launch", target])
    elif kind in ("file", "reveal"):
        path = os.path.realpath(target)
        if not os.path.isabs(target) or not os.path.exists(path):
            raise Refused(f"not a local path: {target!r}")
        _spawn(reveal_command(path) if kind == "reveal" else ["xdg-open", path])
    elif kind == "url":
        if not re.match(r"(https?|file)://", target) or any(c in target for c in "\n\r\0"):
            raise Refused(f"url {target!r}")
        _spawn(["xdg-open", target])
    elif kind == "settings":
        if not re.fullmatch(r"[\w-]+", target):
            raise Refused(f"settings page {target!r}")
        command = settings_command(target)
        if not command:
            raise Refused(f"no such settings page: {target!r}")
        _spawn(command)
    elif kind == "suspend":
        _spawn(["systemctl", "suspend"])   # Needs the system bus, hidden inside the bubble.
    else:
        raise Refused(f"launch kind {kind!r}")
