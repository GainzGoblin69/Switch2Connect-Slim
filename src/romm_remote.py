# Switch 2 Connect Slim - lets RomM TV choose the mode while it's open.
#
# This program is free software: you can redistribute it and/or modify it under
# the terms of the GNU General Public License version 3 or later (see LICENSE.md).
#
# RomM TV (a game library for this PC) knows what's about to be played, so it can
# pick the mode: Switch 1 for a Switch game, Wii Real for a Wii game, Xbox for its
# own menus and everything else. Three small files in
# %LOCALAPPDATA%\Switch 2 Connect Slim connect the two:
#   romm-request.json  written by RomM TV: {"id": "...", "mode": "Switch 1", "pid": 1234}
#   romm-status.json   written here: the current mode, and how the request went
#   romm-start.json    written here: how to start this app
# The mode you were in comes back when the request file is gone or RomM TV has
# closed (also after a crash). A mode you pick yourself always wins.

import json
import logging
import os
import sys

logger = logging.getLogger("slim.romm")

POLL_MS = 300
START_KEY = "slim_borrowed_from"  # in the Play profile: the mode to open in next time
USBIP_MODES = ("Switch 1", "Switch 2", "PS5")
WINUHID_MODES = ("Xbox", "Wii", "Wii Real")


def process_alive(pid):
    if os.name != "nt":
        try:
            os.kill(int(pid), 0)
            return True
        except (OSError, ValueError):
            return False
    import ctypes
    from ctypes import wintypes
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    kernel32.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
    kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
    handle = kernel32.OpenProcess(0x00100000, False, int(pid))  # SYNCHRONIZE
    if not handle:
        return ctypes.get_last_error() == 5  # exists, but isn't ours to look at
    try:
        return kernel32.WaitForSingleObject(handle, 0) == 0x102  # still running
    finally:
        kernel32.CloseHandle(handle)


def start_command(app_root, here):
    """How to start this app again, without a console window."""
    if getattr(sys, "frozen", False):
        return [sys.executable, "--background"]
    python = sys.executable
    windowless = os.path.join(os.path.dirname(python), "pythonw.exe")
    return [windowless if os.path.exists(windowless) else python, os.path.join(here, "slim.py"), "--background"]


KINDS = {0x2006: "left", 0x2067: "left", 0x2007: "right", 0x2066: "right", 0x2009: "pro", 0x2069: "pro", 0x2073: "gamecube"}


def kind(products):
    """What a player holds, by the product numbers of their controllers: two Joy-Cons are a pair."""
    return "pair" if len(products) > 1 else KINDS.get(products[0] if products else 0, "pro")


class RommRemote:
    """`window` needs: current_mode(), switch(name), busy(), missing_driver(name),
    remember(name or None), left_in_mouse(previous) and players()."""

    def __init__(self, folder, window, modes, version, alive=process_alive):
        self.folder = folder
        self.window = window
        self.modes = set(modes) - {"Mouse"}
        self.version = version
        self.alive = alive
        self.previous = None   # the user's own mode, while RomM TV has asked for one
        self.last_set = None   # the mode this put in place
        self.request = None    # the last request dealt with
        self.ok = True
        self.error = ""
        self._written = None

    def _path(self, name):
        return os.path.join(self.folder, name)

    def _write(self, name, data):
        temp = self._path(name + ".tmp")
        try:
            with open(temp, "w", encoding="utf-8") as f:
                json.dump(data, f)
            os.replace(temp, self._path(name))
            return True
        except OSError:  # RomM TV is reading it right now: next time
            logger.debug("couldn't write %s", name, exc_info=True)
            return False

    def announce(self, command, cwd):
        self._write("romm-start.json", {"command": command, "cwd": cwd})

    def _read_request(self):
        """The request in force, None if there isn't one, or False if it can't be read right now."""
        try:
            with open(self._path("romm-request.json"), encoding="utf-8") as f:
                data = json.load(f)
        except FileNotFoundError:
            return None
        except (OSError, ValueError):
            return False
        if not isinstance(data, dict) or data.get("mode") not in self.modes:
            return None
        try:
            return data if self.alive(int(data["pid"])) else None
        except (KeyError, TypeError, ValueError):
            return None

    def poll(self):
        if not self.window.busy():
            request = self._read_request()
            if request:
                if request.get("id") != self.request:
                    self._borrow(request)
            elif request is None and self.request is not None:
                self._give_back()
        self._report()

    def _borrow(self, request):
        self.request = request.get("id")
        current = self.window.current_mode()
        if self.previous is None:
            self.previous = current if current != "Mouse" else None
        elif current not in (self.last_set, "Mouse"):
            self.previous = current  # picked by hand since: that's the one to go back to
        mode = request["mode"]
        self.ok, self.error = True, ""
        if mode != current:
            missing = self.window.missing_driver(mode)
            if missing:
                self.ok = False
                self.error = f"{mode} needs the {missing} driver. Click {mode} in Switch 2 Connect Slim once to install it."
            else:
                self.window.remember(self.previous)
                self.window.switch(mode)
                if self.window.current_mode() != mode:
                    self.ok, self.error = False, f"Couldn't switch to {mode}."
        self.last_set = self.window.current_mode()
        logger.info("RomM TV asked for %s: %s", mode, "done" if self.ok else self.error)

    def _give_back(self):
        previous, current = self.previous, self.window.current_mode()
        self.previous = self.request = None
        self.ok, self.error = True, ""
        self.window.remember(None)
        if previous is None:
            return
        if current == "Mouse":
            self.window.left_in_mouse(previous)
        elif current == self.last_set and current != previous:
            logger.info("RomM TV is done: back to %s", previous)
            self.window.switch(previous)

    def _report(self):
        status = {
            "pid": os.getpid(), "version": self.version, "mode": self.window.current_mode(),
            "request": self.request, "ok": self.ok, "error": self.error, "players": self.window.players(),
            "pads": self.window.pads(),
        }
        if self.window.busy():
            return
        if status != self._written and self._write("romm-status.json", status):
            self._written = status

    def close(self):
        try:
            os.remove(self._path("romm-status.json"))
        except OSError:
            pass
