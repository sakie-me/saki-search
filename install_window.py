#!/usr/bin/env python3
# Copyright (C) 2026 SAKIΞ (https://sakie.me)
# SPDX-License-Identifier: GPL-3.0-only
# Additional terms (credits, name of modified versions): see NOTICE
"""Run install.py with windows (kdialog) instead of a terminal, for "Install Saki Search"."""
import os
import shutil
import subprocess
import sys
from pathlib import Path

sys.dont_write_bytecode = True
import install  # noqa: E402
from install_tools import Stop, run, tr  # noqa: E402

HERE = Path(__file__).resolve().parent
ADD = {                                           # unattended: the window has already asked
    "arch": "pacman -S --needed --noconfirm",
    "debian": "apt-get update; DEBIAN_FRONTEND=noninteractive apt-get install -y",
    "fedora": "dnf install -y",
    "suse": "zypper --non-interactive install",
}


def dialog(*args):
    return subprocess.run(["kdialog", "--title", "Saki Search", "--icon", "system-search", *args],
                          capture_output=True, text=True)


def ask(text, yes, no, cancel=None):
    """Ask a question; return None for cancel and for the window's cross."""
    kind = ["--yesnocancel", text, "--cancel-label", cancel] if cancel else ["--yesno", text]
    return {0: True, 1: False}.get(dialog(*kind, "--yes-label", yes, "--no-label", no).returncode)


class Busy:
    def __init__(self, text):
        self.text = text

    def __enter__(self):
        self.ref = dialog("--progressbar", self.text, "0").stdout.split()
        self.call("showCancelButton", "b", "false")      # Cancelling would close the window, not stop the work.

    def __exit__(self, *_error):
        self.call("close")

    def call(self, *what):
        if len(self.ref) == 2:
            run("busctl", "--user", "call", *self.ref, "org.kde.kdialog.ProgressDialog", *what, check=False)


def as_root(script):
    """Run a script as root with pkexec, or systemd where it is missing."""
    if shutil.which("pkexec"):
        return run("pkexec", "/bin/sh", "-c", script, check=False)
    # The password window shows the unit's name: keep it readable.
    return run("systemd-run", "--quiet", "--collect", "--wait", "--pipe", "--unit=add-tools-for-saki-search",
               "/bin/sh", "-c", script, check=False)


def add_missing():
    """Offer to add what is missing; return True if something was added."""
    missing, system, packages = install.find_missing()
    if not missing:
        return False
    names = list(dict.fromkeys(tr(n[1]) for n in missing if system in n[3]))
    required = any(n[2] for n in missing)
    if Path("/run/ostree-booted").exists() or not packages or any(n[2] and system not in n[3] for n in missing):
        if required:
            install.check_needs()
            raise Stop("\n".join(said))
        return False
    command = f"{install.FAMILIES[system]} {' '.join(packages)}"
    text = (tr("Saki Search uses these free tools, and they are missing on this PC:") if required else
            tr("Saki Search can work right now. It does more with these free tools, missing on this PC:")) + "\n\n"
    text += "\n".join(f"• {n}" for n in names) + "\n\n"
    text += tr("Add them? They come from your distribution, and your system will ask for the password.")
    answer = ask(text, tr("Add them"), tr("Cancel") if required else tr("Go on without"), None if required else tr("Cancel"))
    if answer is None or required and not answer:
        raise SystemExit
    if not answer:
        return False
    with Busy(tr("Adding what is missing. This can take a few minutes…")):
        done = as_root(f"{ADD[system]} {' '.join(packages)}")
    if done.returncode:
        raise Stop(tr("They were not added, so nothing was installed.\n\nTo add them yourself, in a terminal:\n{command}", command=command))
    return True


said = []


def main():
    install.say = said.append
    again = sys.argv[1:] == ["--again"]
    install.check_session()
    here = install.STATE.exists()
    if not again:
        if here:
            answer = ask(tr("Saki Search is already on this PC. Your settings stay, whatever you choose."),
                         tr("Update"), tr("Remove"), tr("Cancel"))
            if answer is None:
                return
            if not answer:
                with Busy(tr("Removing Saki Search…")):
                    install.uninstall()
                return dialog("--msgbox", said[0])
        elif not ask(tr("Install Saki Search?\n\nIt goes into your home folder, for you only. The {key} key will open it "
                        "instead of the Plasma menu.", key=install.desktop.KEY), tr("Install"), tr("Cancel")):
            return
        install.check_not_someone_elses()
        if add_missing():
            os.execv(sys.executable, [sys.executable, str(HERE / "install_window.py"), "--again"])
    with Busy(tr("Updating Saki Search…") if here else tr("Installing Saki Search…")):
        install.install()
    # The last two lines said: the key that opens it, and how files come in.
    end = [said[-2]]
    if not here:
        missing, system, _packages = install.find_missing()
        end += [said[-1].split("\n")[0], *dict.fromkeys(tr("Not in this distribution's own repositories: {need}", need=tr(n[1]))
                                                        for n in missing if system not in n[3])]
    dialog("--msgbox", "\n\n".join(end))


if __name__ == "__main__":
    if not shutil.which("kdialog"):
        os.execvp("konsole", ["konsole", "--hold", "-e", "/usr/bin/python3", str(HERE / "install.py")])
    try:
        main()
    except Stop as e:
        dialog("--error", str(e))
    except Exception as e:
        dialog("--error", tr("Unexpected error: {error}", error=f"{type(e).__name__}, {e}"))
