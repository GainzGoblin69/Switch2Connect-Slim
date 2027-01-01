# Switch 2 Connect Slim - a stripped-down window for Switch 2 Connect.
#
# Based on Switch 2 Connect v3.5, Copyright (C) 2026 TommyWabg
# (https://github.com/TommyWabg/Switch2Connect). Modified version.
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with this program.  If not, see <https://www.gnu.org/licenses/>.
#
# What this file does
# -------------------
# The original app's engine (chip link, controller decoding, gyro, USBIP and
# WinUHid virtual controllers) is reused unchanged. The original window is still
# built, because the engine's handlers read its widgets, but it is hidden and
# replaced with one small window offering only:
#   * connection status (ESP32-S3 chip only - the PC's Bluetooth is never used)
#   * connected controllers, with a Disconnect button each
#   * mode: Switch 1, Switch 2, PS5, Xbox, or Mouse
#   * Calibrate Gyro
#   * chip firmware tools and Start with Windows

import sys
import os

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

if __name__ == "__main__" and "--show-kofi" in sys.argv:
    # The slim window has no Ko-fi popup; ignore a stray request for one.
    sys.exit(0)

if __name__ == "__main__" and "--dualsense-server" in sys.argv:
    # The PS5 (USBIP DualSense) server runs as a child of this same executable.
    _idx = sys.argv.index("--dualsense-server")
    try:
        from dualsense_server_process import main as _dualsense_server_main
        _dualsense_server_main(sys.argv[_idx + 1:])
    except Exception:
        try:
            import traceback
            _log_dir = os.path.join(
                os.environ.get("LOCALAPPDATA", os.path.expanduser("~")),
                "Switch 2 Connect",
            )
            os.makedirs(_log_dir, exist_ok=True)
            with open(os.path.join(_log_dir, "dualsense_server.log"), "a", encoding="utf-8") as _f:
                _f.write("DualSense server child crashed:\n")
                _f.write(traceback.format_exc())
                _f.write("\n")
        except Exception:
            pass
        sys.exit(1)
    sys.exit(0)

import logging
import logging.handlers

APP_ROOT = os.path.dirname(HERE)

if __name__ == "__main__":
    import slim_updater
    if "--wait-pid" in sys.argv:
        # Restarted by an update: let the old copy release the chip first.
        try:
            slim_updater.wait_for_process_exit(sys.argv[sys.argv.index("--wait-pid") + 1])
        except (IndexError, ValueError):
            pass
    if not getattr(sys, "frozen", False):
        slim_updater.apply_pending_updates(APP_ROOT)

# Keep a log, so problems can be reported: %LOCALAPPDATA%\Switch 2 Connect Slim\slim.log
LOG_DIR = os.path.join(os.environ.get("LOCALAPPDATA", os.path.expanduser("~")), "Switch 2 Connect Slim")
try:
    os.makedirs(LOG_DIR, exist_ok=True)
    _handlers = [logging.handlers.RotatingFileHandler(
        os.path.join(LOG_DIR, "slim.log"), maxBytes=2_000_000, backupCount=2, encoding="utf-8")]
except OSError:
    _handlers = []
if sys.stderr is not None:
    _handlers.append(logging.StreamHandler())
logging.basicConfig(level=logging.INFO, handlers=_handlers,
                    format="%(asctime)s %(levelname)s %(name)s: %(message)s")

import asyncio
import subprocess
import threading
import time
import webbrowser
import tkinter as tk

from PIL import Image, ImageTk

import gui
import cemuhook_udp
import controller as controller_module
import controller_art
import virtual_wiimote
import dolphin_wii
import romm_remote
import slim_updater
import discoverer
from gui import ControllerWindow, CONFIG

logger = logging.getLogger("slim")


def _attach_log_file():
    """Keep writing slim.log after the original engine takes over logging.

    When controller.py loads it removes every log handler and sends all logging
    through one queue to the console only, so a windowless .exe wrote nothing past
    startup. Add slim.log's file handler to that queue's listener.
    """
    file_handler = next((h for h in _handlers if isinstance(h, logging.handlers.RotatingFileHandler)), None)
    listener = getattr(controller_module, "_log_listener", None)
    if file_handler is None or listener is None:
        return
    if file_handler not in listener.handlers:
        listener.handlers = tuple(listener.handlers) + (file_handler,)


_attach_log_file()

# Controllers connect only through the chip; never through the PC's Bluetooth.
discoverer.CHIP_ONLY = True
# Motion for Dolphin: player 1 is always DSU pad 0, player 2 pad 1, and so on,
# matching the "Switch2Connect Wii P1-P4" profiles.
cemuhook_udp.PAD_BY_PLAYER_SLOT = True

SLIM_VERSION_NUMBER = "1.23"
CHIP_NAME = "ESP32-S3 N16R8"
SLIM_VERSION = f"Slim {SLIM_VERSION_NUMBER} (based on v3.5)"

PLAY_PROFILE = "Slim Play"
MOUSE_PROFILE = "Slim Mouse"
WII_PROFILE = "Slim Wii"
WII_REAL_PROFILE = "Slim Wii Real"
# Wii mode: Xbox buttons for Dolphin, plus right Joy-Con motion over Cemuhook/DSU.
WII_DRIVER = ("WinUHid", "Xbox One")

# Mode name -> (virtual controller driver, emulation mode)
GAME_MODES = {
    "Switch 1": ("USBIP", "Switch1"),
    "Switch 2": ("USBIP", "Switch2"),
    "PS5": ("USBIP", "PS5"),
    "Xbox": ("WinUHid", "Xbox One"),
}
MODE_ORDER = ["Switch 1", "Switch 2", "PS5", "Xbox", "Wii", "Wii Real", "Mouse"]
MODE_HINTS = {
    "Switch 1": "Joy-Cons and Pro Controller appear as Switch 1 controllers (for emulators).",
    "Switch 2": "Controllers appear as a Switch 2 Pro Controller (for emulators).",
    "PS5": "Controllers appear as a PS5 DualSense, with gyro, rumble and haptics.",
    "Xbox": "Controllers appear as an Xbox One controller.",
    "Wii": "For Dolphin: right Joy-Con = Wii Remote, left Joy-Con = Nunchuk. "
           "Click Set Up Dolphin once, then load the profile in Dolphin.",
    "Wii Real": "For Dolphin: each player shows up as a real Wii Remote Plus (MotionPlus built in) with a Nunchuk. In Dolphin, "
                "set the Wii Remote to Real Wii Remote and tick Continuous Scanning. R recenters the pointer. "
                "Hold SL + SR on the left Joy-Con for 3 seconds to unplug or plug in the Nunchuk.",
    "Mouse": "Gyro moves the mouse. ZR = left click, ZL = right click. The stick on the Joy-Con "
             "moving the mouse scrolls (up/down/left/right). "
             "Hold SL + SR on the right Joy-Con for 3 seconds to go back.",
}
CATEGORIES = ["xbox", "ps4", "ps5_winuhid", "ps5_usbip", "switch1", "switch2"]

# 3-second holds:
#   right Joy-Con SL + SR (or GL + GR on a Pro Controller 2): Mouse mode on/off
#   left Joy-Con SL + SR: unplug / plug in the Nunchuk (Wii Real mode)
# Turn controllers off after this long with no buttons, sticks, motion or optical
# sensor movement (when the toggle is on).
AUTO_OFF_SECONDS = 10 * 60
AUTO_OFF_POLL_MS = 5000
COMBO_HOLD_SECONDS = 3.0
COMBO_POLL_MS = 25
# Hold C (right Joy-Con) or Capture (left Joy-Con), then press SL + SR on a Joy-Con:
# that Joy-Con becomes its own sideways controller (press again to go back).
HOTKEY_MODIFIERS = 0x00004000 | 0x00002000          # C, Capture
SIDE_BUTTONS = {"left": (0x00200000, 0x00100000),     # SL_L, SR_L
                "right": (0x00000020, 0x00000010)}    # SL_R, SR_R
COMBO_ACTIONS = (
    ("mouse", 0x00000020, 0x00000010),    # right Joy-Con: SL_R + SR_R
    ("mouse", 0x02000000, 0x01000000),    # Pro Controller 2: GL + GR
    ("nunchuk", 0x00200000, 0x00100000),  # left Joy-Con: SL_L + SR_L
)
# Chirp played on the controller when Mouse mode turns on (pitch rising) or off
# (falling): three notes, each a short low thump for the "strong" feel followed by
# a quick high-frequency sweep, which is the part the Joy-Con's actuator makes
# audible. Frequencies are HD rumble codes (9-bit, higher = higher pitch; the app's
# own sharp "tick" effect uses up to about 0x1F2). Amplitudes are 10-bit and the
# two bands together stay inside the Joy-Con's 1023 budget.
CHIRP_NOTE_BASES_UP = (0x190, 0x1B0, 0x1D0)
CHIRP_SWEEP_STEP = 0x0A
CHIRP_SWEEP_STEPS = 4
CHIRP_SWEEP_SECONDS = 0.025
CHIRP_THUMP_SECONDS = 0.035
CHIRP_GAP_SECONDS = 0.06
CHIRP_THUMP = dict(lf_freq=0x0A0, lf_amp=700, hf_freq=0x1E1, hf_amp=0)
CHIRP_HF_AMP = 950
# Nunchuk unplug / plug in sound: two held notes (no sweep, unlike the Mouse chirp).
NUNCHUK_NOTE_LOW = 0x160
NUNCHUK_NOTE_HIGH = 0x1D8
NUNCHUK_THUMP = dict(lf_freq=0x080, lf_amp=760, hf_freq=0x1E1, hf_amp=0)
# Quick tick when the gyro takes over the mouse after the Joy-Con is lifted.
GYRO_TAKEOVER_TICK = dict(lf_freq=0x0C0, lf_amp=250, hf_freq=0x1C8, hf_amp=600)
GYRO_TAKEOVER_SECONDS = 0.05

# Optical (mouse) sensor: wait this long after the Joy-Con is lifted before the
# gyro moves the mouse. Up/down speed is a user setting (slider).
OPTICAL_GYRO_HOLDOFF = 1.0
IR_Y_SCALE_DEFAULT = 1.5
IR_Y_SCALE_RANGE = (0.5, 3.0)
MOUSE_SPEED_DEFAULT = 1.0
MOUSE_SPEED_RANGE = (0.5, 5.0)

BG = gui.background_color
BLOCK = gui.block_color
ACCENT = gui.highlight_color
TEXT = gui.text_color
GRAY = gui.button_gray
DIM = "#A0A0A0"
GOOD = "#55CC55"
WARN = "#FF8800"


def _clean_profile(profile, mouse, wii=False):
    """Turn every extra mouse feature off; Mouse mode turns gyro-as-mouse on and
    Wii mode sends motion to Dolphin over Cemuhook."""
    profile["change_profile_list"] = False
    profile["profile_switching_combo"] = ""
    profile["assigned_apps"] = []
    profile["djg_enabled"] = False
    profile["gyro_control_mode"] = "Mouse"
    profile["gyro_always_active"] = bool(mouse)
    profile["gyro_passthrough_mode"] = "Cemuhook" if wii else "Default"
    if wii:
        profile["driver_type"], profile["simulation_mode"] = WII_DRIVER
    stored = profile.get("mode_shift_enabled")
    stored = dict(stored) if isinstance(stored, dict) else {}
    stored["Mouse"] = True  # in Mouse mode, ZR/ZL click and the right stick moves the mouse
    profile["mode_shift_enabled"] = stored
    for cat in CATEGORIES:
        data = profile.get(cat)
        if not isinstance(data, dict):
            continue
        # The optical (mouse) sensor works only in Mouse mode, so resting a Joy-Con
        # on a table never moves the mouse while playing.
        ir_function = "Default" if mouse else "None"
        scoped = data.get("in_app_gyro_mode_mappings")
        for ir in (data.get("joycon_ir_sensor"),
                   scoped.get("joycon_ir_sensor") if isinstance(scoped, dict) else None):
            if isinstance(ir, dict):
                for side in ("left", "right"):
                    if isinstance(ir.get(side), dict):
                        ir[side]["function"] = ir_function
        if mouse:
            # The stick on the Joy-Con moving the mouse is a 4-way scroll wheel (set
            # live by controller.MOUSE_SIDE_STICK_SCROLL); no stick moves the mouse.
            for scope_data in (data, data.get("in_app_gyro_mode_mappings")):
                if isinstance(scope_data, dict):
                    for key in ("l_joystick", "r_joystick"):
                        if scope_data.get(f"{key}_mapping") == "Mouse":
                            scope_data[f"{key}_mapping"] = "Default"
                        scope_data[f"{key}_scroll_mode"] = "Up/Down/Left/Right"
        # The defaults put "Change Profile" on the right Joy-Con's SR rail button,
        # which would cycle profiles behind the slim window's back.
        for scope in (data, data.get("in_app_gyro_mode_mappings")):
            if isinstance(scope, dict) and scope.get("srr_mapping") == "Change Profile":
                scope["srr_mapping"] = "Default"
        # C and Capture are the sideways hotkey's buttons, so they do nothing else:
        # the defaults made C start a gyro calibration (Xbox, PS4, Switch 1) and
        # Capture press PrtSc (a Windows screenshot) or the Switch's Capture.
        for scope in (data, data.get("in_app_gyro_mode_mappings")):
            if isinstance(scope, dict):
                scope["c_mapping"] = "None"
                scope["capt_mapping"] = "None"


class _RommWindow:
    """What romm_remote may ask of this app's window."""

    def __init__(self, window):
        self.w = window

    def current_mode(self):
        return self.w._current_mode()

    def busy(self):
        return bool(self.w._slim_busy)

    def switch(self, name):
        self.w._on_mode_clicked(name)

    def missing_driver(self, name):
        """The driver this mode still needs, so a game's start is never held up by an install question.

        These are the same checks the mode buttons make before they ask."""
        if name in romm_remote.USBIP_MODES:
            status = gui.get_usbip_status()
            ready = status.installed or (status.unknown and os.path.exists("C:\\Program Files\\USBip\\usbip.exe"))
            return None if ready else "USBIP"
        status = gui.get_winuhid_status()
        ready = status.installed or (status.unknown and gui.verify_winuhid_runtime(attempts=2))
        return None if ready and virtual_wiimote.driver_available() else "WinUHid"

    def remember(self, name):
        play = CONFIG.profiles[PLAY_PROFILE]
        if name is None:
            play.pop(romm_remote.START_KEY, None)
        else:
            play[romm_remote.START_KEY] = name

    def left_in_mouse(self, previous):
        """Mouse mode was turned on by hand: leave it, but come back from it to the user's own mode."""
        self.w._mode_before_mouse = previous
        SlimWindow._set_start_mode(CONFIG.profiles[PLAY_PROFILE], previous)

    def players(self):
        return sum(1 for vc in (getattr(self.w, "current_controllers", None) or [])
                   if vc is not None and getattr(vc, "controllers", None))

    def pads(self):
        """What each of those players holds, in the same order, for RomM TV's pictures of who's who."""
        return [romm_remote.kind([getattr(getattr(c, "controller_info", None), "product_id", 0) for c in list(vc.controllers)])
                for vc in (getattr(self.w, "current_controllers", None) or [])
                if vc is not None and getattr(vc, "controllers", None)]


class SlimWindow(ControllerWindow):
    # ------------------------------------------------------------------ setup
    def init_interface(self):
        self._slim_frame = None
        self._slim_busy = False
        self._update_info = None
        logger.info("Switch 2 Connect Slim %s starting (%s)", SLIM_VERSION_NUMBER,
                    "exe" if getattr(sys, "frozen", False) else "source")
        self._prepare_profiles()
        super().init_interface()
        self._load_slim_images()
        self._build_slim()
        self._hide_original()
        self._fit_slim_window()
        self._sync_cemuhook()
        self.root.title("Switch 2 Connect Slim")
        self.root.after(1000, self._slim_tick)
        self.root.after(4000, lambda: self._check_for_updates(silent=True))
        self._combo_holds = {}
        self._mode_before_mouse = None
        self.root.after(COMBO_POLL_MS, self._poll_mouse_combo)
        self.root.after(AUTO_OFF_POLL_MS, self._poll_auto_off)
        self._romm = romm_remote.RommRemote(LOG_DIR, _RommWindow(self), MODE_ORDER, SLIM_VERSION_NUMBER)
        self._romm.announce(romm_remote.start_command(APP_ROOT, HERE), APP_ROOT)
        self.root.after(1500, self._poll_romm)
        if "--background" in sys.argv:  # started by RomM TV, which stays in front
            self.root.after(300, self.root.iconify)
        controller_module.IR_MOUSE_Y_SCALE = self._ir_y_scale()
        controller_module.MOUSE_SPEED_SCALE = self._mouse_speed()
        controller_module.OPTICAL_GYRO_HOLDOFF_SECONDS = OPTICAL_GYRO_HOLDOFF
        controller_module.OPTICAL_GYRO_RELEASE_CALLBACK = self._on_gyro_takeover

    def _prepare_profiles(self):
        """Create the two profiles this window uses and start in Play mode."""
        # The app's own idle turn-off (the toggle) replaces the original engine's
        # Auto Disconnect, which has no switch here: keep that one off.
        if getattr(CONFIG, "auto_disconnect_mode", "OFF") != "OFF":
            CONFIG.auto_disconnect_mode = "OFF"
        for name, mouse, wii in ((PLAY_PROFILE, False, False), (MOUSE_PROFILE, True, False),
                                 (WII_PROFILE, False, True), (WII_REAL_PROFILE, False, False)):
            if name not in CONFIG.profiles:
                prof = CONFIG.get_default_profile_dict()
                prof["driver_type"] = "USBIP"
                prof["simulation_mode"] = "PS5"
                CONFIG.profiles[name] = prof
            _clean_profile(CONFIG.profiles[name], mouse, wii)
        # Open in the last game mode (Wii included), never in Mouse mode.
        play = CONFIG.profiles[PLAY_PROFILE]
        # Closed while RomM TV had picked the mode: open in the user's own one.
        self._set_start_mode(play, play.pop(romm_remote.START_KEY, None))
        driver = play.get("driver_type") or "USBIP"
        emu = play.get("simulation_mode") or "PS5"
        if (driver, emu) not in GAME_MODES.values():
            driver, emu = GAME_MODES["PS5"]
            play["driver_type"], play["simulation_mode"] = driver, emu
        start_profile = PLAY_PROFILE
        if play.get("slim_start_in_wii"):
            start_profile = WII_PROFILE
            driver, emu = WII_DRIVER
        elif play.get("slim_start_mode") == "Wii Real":
            # Wii Real keeps the Play mode's virtual controller; only Wii Remotes are added.
            start_profile = WII_REAL_PROFILE
            real = CONFIG.profiles[WII_REAL_PROFILE]
            real["driver_type"], real["simulation_mode"] = driver, emu
        CONFIG.active_profile = start_profile
        CONFIG.driver_type = driver
        CONFIG.preferred_driver_type = driver
        CONFIG.simulation_mode = emu
        if driver == "USBIP":
            CONFIG.usbip_sim_mode = emu
        elif driver == "WinUHid":
            CONFIG.winuhid_sim_mode = emu
        try:
            CONFIG._bump_settings_generation()
        except Exception:
            pass
        CONFIG.save_config()

    # The original window resizes itself to fit its own (now hidden) content.
    # The slim window has a fixed layout, so those helpers do nothing here.
    def _queue_width_reconcile(self, delay=0):
        pass

    def _reconcile_main_window_width(self):
        pass

    def _queue_monitor_scale_check(self, delay=80):
        pass

    def _poll_monitor_work_area(self):
        pass

    def _apply_monitor_scaling_if_needed(self):
        pass

    def _restore_dpi_independent_window_size(self, expected_dpi=None):
        pass

    def _prewarm_kofi_window(self):
        pass

    def _hide_original(self):
        """Hide every part of the original window; keep only the slim frame."""
        if self.root is None:
            return
        for child in self.root.winfo_children():
            if child is self._slim_frame:
                continue
            try:
                manager = child.winfo_manager()
                if manager == "pack":
                    child.pack_forget()
                elif manager == "grid":
                    child.grid_forget()
                elif manager == "place":
                    child.place_forget()
            except tk.TclError:
                pass

    def _fit_slim_window(self):
        try:
            self.root.minsize(1, 1)
            self.root.config(padx=0, pady=0)
            self.root.update_idletasks()
            self.root.geometry("")  # size the window to the slim frame
            self.root.resizable(False, False)
        except tk.TclError:
            pass

    # --------------------------------------------------------------- building
    def _font(self, size, bold=True):
        return gui.scale_font(("Arial", size, "bold" if bold else "normal"))

    def _px(self, value):
        return int(value * gui.scaling_factor)

    def _button(self, parent, text, command, width=None):
        b = tk.Button(parent, text=text, command=command, font=self._font(11),
                      bg=GRAY, fg=TEXT, activebackground=ACCENT, activeforeground=TEXT,
                      bd=0, relief=tk.FLAT, highlightthickness=0, cursor="hand2",
                      padx=self._px(10), pady=self._px(5))
        if width:
            b.config(width=width)
        return b

    def _section(self, title):
        tk.Label(self._slim_frame, text=title, font=self._font(10), bg=BG, fg=DIM,
                 anchor=tk.W).pack(fill=tk.X, pady=(self._px(12), self._px(4)))

    def _build_slim(self):
        p = self._px
        f = tk.Frame(self.root, bg=BG, padx=p(18), pady=p(14))
        self._slim_frame = f
        f.pack(fill=tk.BOTH, expand=True)

        top = tk.Frame(f, bg=BG)
        top.pack(fill=tk.X)
        tk.Label(top, text="Switch 2 Connect", font=self._font(15), bg=BG, fg=TEXT).pack(side=tk.LEFT)
        tk.Label(top, text=SLIM_VERSION, font=self._font(8, bold=False), bg=BG, fg=DIM).pack(
            side=tk.LEFT, padx=(p(8), 0), pady=(p(6), 0))

        # Shown only when a newer version is on GitHub.
        self._update_bar = tk.Frame(f, bg=ACCENT, padx=p(10), pady=p(6))
        self._update_label = tk.Label(self._update_bar, text="", font=self._font(10), bg=ACCENT, fg="#000000")
        self._update_label.pack(side=tk.LEFT)
        self._update_btn = self._button(self._update_bar, "Update Now", self._on_update_now)
        self._update_btn.pack(side=tk.RIGHT)

        self._status_label = tk.Label(f, text=f"Looking for the {CHIP_NAME}...", font=self._font(10),
                                      bg=BG, fg=DIM, anchor=tk.W, justify=tk.LEFT)
        self._status_label.pack(fill=tk.X, pady=(p(6), 0))

        # Players
        self._section("PLAYERS")
        self._players_row = tk.Frame(f, bg=BG)
        self._players_row.pack(fill=tk.X)
        self._players_hint = tk.Label(f, text="", font=self._font(9, bold=False), bg=BG, fg=DIM, anchor=tk.W)
        self._players_hint.pack(fill=tk.X, pady=(p(4), 0))
        self._render_controllers()

        # Mode
        self._section("MODE")
        row = tk.Frame(f, bg=BG)
        row.pack(fill=tk.X)
        self._mode_buttons = {}
        for name in MODE_ORDER:
            b = self._button(row, name, lambda n=name: self._on_mode_clicked(n), width=8)
            b.pack(side=tk.LEFT, padx=(0, p(6)))
            self._mode_buttons[name] = b
        self._mode_hint = tk.Label(f, text="", font=self._font(9, bold=False), bg=BG, fg=DIM,
                                   anchor=tk.W, justify=tk.LEFT, wraplength=p(600))
        self._mode_hint.pack(fill=tk.X, pady=(p(6), 0))

        # Mouse settings: shown only in Mouse mode, right under the mode buttons.
        self._mouse_frame = tk.Frame(f, bg=BG)
        tk.Label(self._mouse_frame, text="MOUSE", font=self._font(10), bg=BG, fg=DIM,
                 anchor=tk.W).pack(fill=tk.X, pady=(p(12), p(4)))
        self._mouse_speed_var = tk.DoubleVar(value=self._mouse_speed())
        self._ir_y_var = tk.DoubleVar(value=self._ir_y_scale())
        for label, var, rng, command in (
                ("Sensor speed", self._mouse_speed_var, MOUSE_SPEED_RANGE, self._on_mouse_speed_changed),
                ("Sensor up/down speed", self._ir_y_var, IR_Y_SCALE_RANGE, self._on_ir_y_changed)):
            srow = tk.Frame(self._mouse_frame, bg=BG)
            srow.pack(fill=tk.X)
            tk.Label(srow, text=label, font=self._font(10), bg=BG, fg=TEXT, width=18,
                     anchor=tk.W).pack(side=tk.LEFT)
            tk.Scale(srow, from_=rng[0], to=rng[1], resolution=0.1, orient=tk.HORIZONTAL,
                     variable=var, command=command, length=p(260), bg=BG, fg=TEXT,
                     troughcolor=GRAY, highlightthickness=0, bd=0, activebackground=ACCENT,
                     font=self._font(9)).pack(side=tk.LEFT, padx=(p(10), 0))
        tk.Label(self._mouse_frame,
                 text="These are for sliding a Joy-Con on a desk; gyro speed doesn't change. Raise "
                      "sensor up/down speed if sliding up/down is slower than left/right. After you lift "
                      "the Joy-Con, the gyro takes over after 1 second, with a quick buzz.",
                 font=self._font(9, bold=False), bg=BG, fg=DIM, anchor=tk.W, justify=tk.LEFT,
                 wraplength=p(600)).pack(fill=tk.X)

        # Gyro
        self._section("GYRO")
        grow = tk.Frame(f, bg=BG)
        grow.pack(fill=tk.X)
        self._calib_btn = self._button(grow, "Calibrate Gyro", self._on_calibrate)
        self._calib_btn.pack(side=tk.LEFT)
        self._calib_label = tk.Label(grow, text="Put the controllers down on a flat surface first.",
                                     font=self._font(9, bold=False), bg=BG, fg=DIM, anchor=tk.W)
        self._calib_label.pack(side=tk.LEFT, padx=(p(10), 0))

        # Extras
        self._section("OTHER")
        orow = tk.Frame(f, bg=BG)
        orow.pack(fill=tk.X)
        self._button(orow, "Set Up Dolphin", self._on_setup_dolphin).pack(side=tk.LEFT)
        self._button(orow, "Chip Firmware...", self._on_chip_firmware).pack(side=tk.LEFT, padx=(p(6), 0))
        self._check_btn = self._button(orow, "Check for Updates", lambda: self._check_for_updates(silent=False))
        self._check_btn.pack(side=tk.LEFT, padx=(p(6), 0))
        self._button(orow, "Open Log", self._on_open_log).pack(side=tk.LEFT, padx=(p(6), 0))
        self._startup_var = tk.BooleanVar(value=bool(getattr(CONFIG, "open_when_startup", False)))
        toggles = tk.Frame(f, bg=BG)
        toggles.pack(fill=tk.X, pady=(p(8), 0))
        check = dict(font=self._font(10), bg=BG, fg=TEXT, selectcolor=GRAY, activebackground=BG,
                     activeforeground=TEXT, highlightthickness=0, bd=0, anchor=tk.W)
        tk.Checkbutton(toggles, text="Start with Windows", variable=self._startup_var,
                       command=self._on_startup_toggled, **check).pack(side=tk.LEFT)
        self._auto_off_var = tk.BooleanVar(value=self._auto_off_enabled())
        tk.Checkbutton(toggles, text="Turn off controllers after 10 minutes idle",
                       variable=self._auto_off_var, command=self._on_auto_off_toggled,
                       **check).pack(side=tk.LEFT, padx=(p(16), 0))

        self._refresh_mode_buttons()

    # ----------------------------------------------------------------- status
    def update_header_status(self):
        super().update_header_status()
        self._refresh_status()

    def _refresh_status(self):
        label = getattr(self, "_status_label", None)
        if label is None:
            return
        if not getattr(self, "esp32s3_detected", False):
            label.config(text=f"{CHIP_NAME} not found. Plug its OTG port into this PC.", fg=WARN)
            return
        status = getattr(self, "_esp32_last_rendered_status", "") or "Initializing"
        if status == "Ready":
            label.config(text=f"{CHIP_NAME}: Ready", fg=GOOD)
        elif status in ("Boot",):
            label.config(text=f"{CHIP_NAME} is in BOOT mode. Unplug it and plug it back in without holding BOOT.",
                         fg=WARN)
        elif status == "Error":
            label.config(text=f"{CHIP_NAME} firmware needs an update. Click Chip Firmware...", fg="#FF4444")
        else:
            label.config(text=f"{CHIP_NAME}: {status}...", fg=DIM)

    def update(self, controllers_info):
        super().update(controllers_info)
        self._hide_original()
        self._render_controllers()
        self._sync_wiimotes()

    def _slim_tick(self):
        """Once a second: keep the original window hidden and the status current."""
        if getattr(self, "is_quitting", False):
            return
        try:
            self._hide_original()
            self._refresh_status()
            self._refresh_mode_buttons()
            self._sync_wiimotes()
        except Exception:
            logger.debug("slim tick failed", exc_info=True)
        self.root.after(1000, self._slim_tick)

    # ---------------------------------------------------------------- players
    def _load_slim_images(self):
        """Controller pictures from the original app, sized for the player cards."""
        self._slim_images = {}
        self._slim_pil = {}
        self._tinted_cache = {}
        self._logged_colors = set()
        files = {
            "pair": "joycon2leftandright.png",
            "left": "joycon2left.png", "right": "joycon2right.png",
            "left_h": "joycon2left_sideway.png", "right_h": "joycon2right_sideway.png",
            "pro": "procontroller2.png", "gc": "nsogamecubecontroller.png",
        }
        for key, name in files.items():
            try:
                img = Image.open(gui.get_resource("images/" + name))
                w, h = img.size
                scale = gui.scaling_factor * 0.85
                img = img.resize((max(1, int(w * scale)), max(1, int(h * scale))), Image.LANCZOS)
                img = img.convert("RGBA")
                self._slim_pil[key] = img
                self._slim_images[key] = ImageTk.PhotoImage(img, master=self.root)
            except Exception:
                logger.warning("Could not load controller picture %s", name, exc_info=True)

    def _image_key_for(self, vc):
        """Which picture to show, and the controllers it shows (left to right)."""
        controllers = [c for c in (getattr(vc, "controllers", None) or []) if c is not None]
        try:
            horizontal = getattr(vc, "hold_mode", "Vertical") == "Horizontal"
            if not vc.is_single():
                left = next((c for c in controllers if c.is_joycon_left()), None)
                right = next((c for c in controllers if c.is_joycon_right()), None)
                return "pair", [left, right]
            if vc.is_single_joycon_right():
                return ("right_h" if horizontal else "right"), controllers[:1]
            if vc.is_single_joycon_left():
                return ("left_h" if horizontal else "left"), controllers[:1]
            pid = getattr(controllers[0].controller_info, "product_id", 0)
            if pid == gui.NSO_GAMECUBE_CONTROLLER_PID:
                return "gc", controllers[:1]
        except Exception:
            logger.debug("controller picture choice failed", exc_info=True)
        return "pro", controllers[:1]

    def _controller_colors(self, c):
        """(shell, accent) RGB tuples read from the controller, or None.

        Switch 2 controllers store four colors in their info block. The app's own
        placeholder for a chip-connected controller puts its accent (cyan) in the
        third field, so: field 1 = shell, field 3 = accent. All four are logged
        once per controller so this can be checked.
        """
        info = getattr(c, "controller_info", None) if c is not None else None
        if info is None or not getattr(info, "raw_data", None):
            return None  # placeholder info: the real colors haven't been read yet
        fields = []
        for name in ("color1", "color2", "color3", "color4"):
            value = getattr(info, name, b"")
            fields.append(tuple(value[:3]) if isinstance(value, (bytes, bytearray)) and len(value) >= 3 else None)
        serial = getattr(info, "serial_number", "") or str(id(c))
        if serial not in self._logged_colors:
            self._logged_colors.add(serial)
            logger.info("Controller %s colors: %s", serial.strip("\x00 "),
                        ", ".join("#%02X%02X%02X" % f if f else "-" for f in fields))
        if fields[0] is None or fields[2] is None:
            return None
        return fields[0], fields[2]

    @staticmethod
    def _tint(img, shell, accent, x_range=None):
        """Repaint a controller picture: the dark shell and the colored accents."""
        out = img.copy()
        px = out.load()
        w, h = out.size
        x0, x1 = x_range if x_range else (0, w)
        shell_dark = max(shell) < 70
        for y in range(h):
            for x in range(x0, x1):
                r, g, b, a = px[x, y]
                if a == 0:
                    continue
                if max(r, g, b) - min(r, g, b) > 60:          # accent (stick ring, rail)
                    px[x, y] = (accent[0], accent[1], accent[2], a)
                elif max(r, g, b) < 70 and not shell_dark:    # shell, unless it's black anyway
                    px[x, y] = (shell[0], shell[1], shell[2], a)
        return out

    def _image_for(self, vc):
        imgs = getattr(self, "_slim_images", {})
        key, shown = self._image_key_for(vc)
        colors = [self._controller_colors(c) for c in shown]
        if key in ("pair", "left", "right", "left_h", "right_h"):
            # Joy-Cons are drawn smooth at the card's size, in their own colors.
            height = max(40, round(130 * gui.scaling_factor * 0.85))
            if key == "pair":
                left_colors, right_colors = colors[0], (colors[1] if len(colors) > 1 else None)
            elif key.startswith("left"):
                left_colors, right_colors = colors[0], None
            else:
                left_colors, right_colors = None, colors[0]
            cache_key = (key, height, left_colors, right_colors)
            cached = self._tinted_cache.get(cache_key)
            if cached is not None:
                return cached
            try:
                photo = ImageTk.PhotoImage(
                    controller_art.render(key, height, left_colors, right_colors), master=self.root)
            except Exception:
                logger.debug("drawing the Joy-Con picture failed", exc_info=True)
                return imgs.get(key) or imgs.get("pro")
            if len(self._tinted_cache) > 64:
                self._tinted_cache.clear()
            self._tinted_cache[cache_key] = photo
            return photo
        # Pro Controller and GameCube controller: the original pictures, with the
        # accent color applied.
        base = imgs.get(key) or imgs.get("pro")
        pil = getattr(self, "_slim_pil", {}).get(key)
        if pil is None or not colors or not colors[0]:
            return base
        cache_key = (key, tuple(colors))
        cached = self._tinted_cache.get(cache_key)
        if cached is not None:
            return cached
        try:
            photo = ImageTk.PhotoImage(self._tint(pil, *colors[0]), master=self.root)
        except Exception:
            logger.debug("tinting failed", exc_info=True)
            return base
        self._tinted_cache[cache_key] = photo
        return photo

    @staticmethod
    def _battery_text(vc):
        levels = []
        for c in getattr(vc, "controllers", None) or []:
            v = getattr(c, "battery_voltage", None) if c is not None else None
            if v is not None:
                levels.append("High" if v > 3.25 else "Medium" if v > 3.125 else "Low")
        if not levels:
            return ""
        if len(levels) == 2:
            return f"L {levels[0]} / R {levels[1]}"
        return f"Battery {levels[0]}"

    def _render_controllers(self):
        row = getattr(self, "_players_row", None)
        if row is None:
            return
        for w in row.winfo_children():
            w.destroy()
        p = self._px
        vcs = list(getattr(self, "current_controllers", None) or [])
        connected = 0
        for index in range(4):
            vc = vcs[index] if index < len(vcs) else None
            live = vc is not None and bool(getattr(vc, "controllers", None))
            card = tk.Frame(row, bg=BLOCK, width=p(150), height=p(196),
                            highlightthickness=2 if live else 0, highlightbackground=ACCENT)
            card.pack(side=tk.LEFT, padx=(0, p(8)))
            card.pack_propagate(False)
            tk.Label(card, text=f"P{index + 1}", font=self._font(12), bg=BLOCK,
                     fg=TEXT if live else DIM).pack(pady=(p(6), 0))
            if not live:
                tk.Label(card, text="Empty", font=self._font(9, bold=False), bg=BLOCK,
                         fg="#707070").pack(expand=True)
                continue
            connected += 1
            img = self._image_for(vc)
            if img is not None:
                tk.Label(card, image=img, bg=BLOCK).pack(expand=True)
            else:
                tk.Label(card, text="Controller", font=self._font(10), bg=BLOCK, fg=TEXT).pack(expand=True)
            tk.Label(card, text=self._battery_text(vc), font=self._font(8, bold=False), bg=BLOCK,
                     fg=DIM).pack()
            manager = getattr(self, "_wiimotes", None)
            if (manager is not None and self._current_mode() == "Wii Real"
                    and manager.is_nunchuk_plugged(index) is False):
                tk.Label(card, text="Nunchuk unplugged", font=self._font(8), bg=BLOCK,
                         fg=WARN).pack()
            b = self._button(card, "Disconnect", lambda i=index: self._on_disconnect(i))
            b.config(font=self._font(8), pady=p(1))
            b.pack(pady=(p(2), p(6)))
        hint = getattr(self, "_players_hint", None)
        if hint is not None:
            hint.config(text="" if connected else
                        "Press a button on a paired controller, or hold SYNC to pair a new one.")

    # ------------------------------------------------------------ auto off
    @staticmethod
    def _auto_off_enabled():
        return bool(CONFIG.profiles.get(PLAY_PROFILE, {}).get("slim_auto_off", False))

    def _on_auto_off_toggled(self):
        on = bool(self._auto_off_var.get())
        CONFIG.profiles.setdefault(PLAY_PROFILE, {})["slim_auto_off"] = on
        CONFIG.save_config()
        self._auto_off_fired = set()
        logger.info("Auto turn-off after 10 minutes idle: %s", "on" if on else "off")

    @staticmethod
    def _idle_seconds(vc, now_wall=None, now_perf=None):
        """Seconds since anyone touched this player: buttons, sticks, motion or the
        optical sensor, on any of its Joy-Cons (so a Joy-Con resting in a pair
        doesn't count against the one being used)."""
        now_wall = time.time() if now_wall is None else now_wall
        now_perf = time.perf_counter() if now_perf is None else now_perf
        idle = None
        for c in getattr(vc, "controllers", None) or []:
            if c is None:
                continue
            ages = []
            for attr in ("last_input_time", "last_motion_time"):
                t = getattr(c, attr, None)
                if t:
                    ages.append(now_wall - float(t))
            optical = getattr(c, "_optical_last_active", None)
            if optical:
                ages.append(now_perf - float(optical))
            if ages:
                age = min(ages)
                idle = age if idle is None else min(idle, age)
        return idle

    def _poll_auto_off(self):
        if getattr(self, "is_quitting", False):
            return
        try:
            fired = self.__dict__.setdefault("_auto_off_fired", set())
            vcs = list(getattr(self, "current_controllers", None) or [])
            live = {id(vc) for vc in vcs if vc is not None}
            fired &= live
            if self._auto_off_enabled() and not self._slim_busy:
                for index, vc in enumerate(vcs):
                    if vc is None or id(vc) in fired:
                        continue
                    idle = self._idle_seconds(vc)
                    if idle is not None and idle >= AUTO_OFF_SECONDS:
                        fired.add(id(vc))
                        logger.info("Auto turn-off: Player %d idle for %d minutes, turning off",
                                    index + 1, int(idle // 60))
                        self._on_disconnect(index)
        except Exception:
            logger.debug("auto turn-off check failed", exc_info=True)
        self.root.after(AUTO_OFF_POLL_MS, self._poll_auto_off)

    def _on_disconnect(self, index):
        blocks = getattr(self, "players_info", None) or []
        if index < len(blocks):
            try:
                blocks[index]._on_close_clicked()
                return
            except Exception:
                logger.exception("Disconnect through the player block failed")
        vcs = getattr(self, "current_controllers", None) or []
        if index < len(vcs) and vcs[index] is not None:
            try:
                vcs[index].trigger_disconnect()
            except Exception:
                logger.exception("Disconnect failed")

    # --------------------------------------------------------------- RomM TV
    @staticmethod
    def _set_start_mode(play, name):
        """Make `name` the mode this app opens in."""
        if name in GAME_MODES:
            play["driver_type"], play["simulation_mode"] = GAME_MODES[name]
        if name in GAME_MODES or name in ("Wii", "Wii Real"):
            play["slim_start_in_wii"] = name == "Wii"
            play["slim_start_mode"] = "Wii Real" if name == "Wii Real" else None

    def _poll_romm(self):
        if getattr(self, "is_quitting", False):
            return
        try:
            self._romm.poll()
        except Exception:
            logger.exception("RomM TV link failed")
        self.root.after(romm_remote.POLL_MS, self._poll_romm)

    # ------------------------------------------------------------------- mode
    def _current_mode(self):
        active = getattr(CONFIG, "active_profile", "")
        if active == MOUSE_PROFILE:
            return "Mouse"
        if active == WII_PROFILE:
            return "Wii"
        if active == WII_REAL_PROFILE:
            return "Wii Real"
        current = (getattr(CONFIG, "driver_type", ""), getattr(CONFIG, "simulation_mode", ""))
        for name, pair in GAME_MODES.items():
            if pair == current:
                return name
        return None

    def _refresh_mode_buttons(self):
        buttons = getattr(self, "_mode_buttons", None)
        if not buttons:
            return
        current = self._current_mode()
        for name, b in buttons.items():
            b.config(bg=ACCENT if name == current else GRAY,
                     state=tk.DISABLED if self._slim_busy else tk.NORMAL,
                     disabledforeground="#DDDDDD")
        if current == "Mouse":
            base = {v: k for k, v in GAME_MODES.items()}.get(
                (getattr(CONFIG, "driver_type", ""), getattr(CONFIG, "simulation_mode", "")), "Xbox")
            hint = MODE_HINTS["Mouse"] + f" Other buttons still act as {base}."
        else:
            hint = MODE_HINTS.get(current, "")
            hint = (hint + "\n" if hint else "") + (
                "Tip: hold SL + SR on the right Joy-Con for 3 seconds to switch to Mouse mode and back. "
                "Hold C (or Capture) and press SL + SR on a Joy-Con to make it its own sideways controller.")
        manager = getattr(self, "_wiimotes", None)
        if current == "Wii Real" and manager is not None and manager.last_error:
            hint = "Couldn't create a virtual Wii Remote: " + manager.last_error
        if self._slim_busy:
            hint = "Switching mode..."
        self._mode_hint.config(text=hint)
        frame = getattr(self, "_mouse_frame", None)
        if frame is not None:
            show = current == "Mouse"
            if show and not frame.winfo_manager():
                frame.pack(fill=tk.X, after=self._mode_hint)
                self._fit_slim_window()
            elif not show and frame.winfo_manager():
                frame.pack_forget()
                self._fit_slim_window()

    def _on_mode_clicked(self, name):
        if self._slim_busy or name == self._current_mode():
            return
        self._slim_busy = True
        self._refresh_mode_buttons()
        self.root.update_idletasks()
        try:
            if name == "Mouse":
                self._mode_before_mouse = self._current_mode()
                self._enter_mouse_mode()
            elif name == "Wii":
                self._enter_wii_mode()
            elif name == "Wii Real":
                self._enter_wii_real_mode()
            else:
                self._enter_game_mode(*GAME_MODES[name])
        except Exception:
            logger.exception("Mode switch to %s failed", name)
            self.show_centered_message("Mode switch failed",
                                       f"Could not switch to {name}. Click Open Log for details.")
        finally:
            self._slim_busy = False
            self._sync_profiles_to_actual()
            self._sync_cemuhook()
            self._refresh_mode_buttons()

    def _enter_game_mode(self, driver, emu):
        play = CONFIG.profiles[PLAY_PROFILE]
        play["driver_type"], play["simulation_mode"] = driver, emu
        play["slim_start_in_wii"] = False
        play["slim_start_mode"] = None
        if CONFIG.active_profile != PLAY_PROFILE:
            # Leaving Mouse or Wii mode. Point Mouse at the current driver so the
            # virtual controller is reused, then switch back to Play.
            if CONFIG.active_profile == MOUSE_PROFILE:
                mouse = CONFIG.profiles[MOUSE_PROFILE]
                mouse["driver_type"], mouse["simulation_mode"] = (
                    getattr(CONFIG, "driver_type", driver), getattr(CONFIG, "simulation_mode", emu))
            self.switch_to_profile(PLAY_PROFILE)
        else:
            # Installs a missing driver if needed (asks first), then recreates the
            # virtual controllers under the new driver and mode.
            self.apply_profile_switch()

    def _enter_wii_mode(self):
        wii = CONFIG.profiles[WII_PROFILE]
        wii["driver_type"], wii["simulation_mode"] = WII_DRIVER
        self.switch_to_profile(WII_PROFILE)
        if CONFIG.active_profile == WII_PROFILE:
            CONFIG.profiles[PLAY_PROFILE]["slim_start_in_wii"] = True
            CONFIG.profiles[PLAY_PROFILE]["slim_start_mode"] = None

    def _enter_wii_real_mode(self):
        # Keeps the current virtual controller (nothing is recreated) and adds a
        # virtual Wii Remote per player; see _sync_cemuhook.
        if not virtual_wiimote.driver_available():
            self.show_centered_message(
                "Wii Real", "Wii Real needs the WinUHid driver. Click Xbox once to install it, "
                            "then try Wii Real again.")
            return
        real = CONFIG.profiles[WII_REAL_PROFILE]
        real["driver_type"] = getattr(CONFIG, "driver_type", "USBIP")
        real["simulation_mode"] = getattr(CONFIG, "simulation_mode", "PS5")
        self.switch_to_profile(WII_REAL_PROFILE)
        if CONFIG.active_profile == WII_REAL_PROFILE:
            play = CONFIG.profiles[PLAY_PROFILE]
            play["slim_start_mode"] = "Wii Real"
            play["slim_start_in_wii"] = False

    def _enter_mouse_mode(self):
        # Mouse mode keeps the current driver and controller type, so nothing is
        # recreated; it only turns gyro-as-mouse on.
        mouse = CONFIG.profiles[MOUSE_PROFILE]
        mouse["driver_type"] = getattr(CONFIG, "driver_type", "USBIP")
        mouse["simulation_mode"] = getattr(CONFIG, "simulation_mode", "PS5")
        self.switch_to_profile(MOUSE_PROFILE)

    def _sync_profiles_to_actual(self):
        """If a driver install was declined, the profile asked for something that
        did not happen. Store what is actually running instead."""
        actual = (getattr(CONFIG, "driver_type", "USBIP"), getattr(CONFIG, "simulation_mode", "PS5"))
        active = getattr(CONFIG, "active_profile", PLAY_PROFILE)
        if active in (PLAY_PROFILE, MOUSE_PROFILE, WII_REAL_PROFILE):
            prof = CONFIG.profiles[active]
            prof["driver_type"], prof["simulation_mode"] = actual
        elif active == WII_PROFILE and actual != WII_DRIVER:
            # The Xbox driver couldn't be used, so Wii mode didn't happen.
            logger.warning("Wii mode needs the WinUHid Xbox driver; running %s instead", actual)
            CONFIG.profiles[PLAY_PROFILE]["slim_start_in_wii"] = False
        try:
            CONFIG.save_config()
        except Exception:
            logger.debug("save failed", exc_info=True)

    def _sync_wiimotes(self):
        manager = getattr(self, "_wiimotes", None)
        if manager is None:
            manager = self._wiimotes = virtual_wiimote.WiimoteManager()
        try:
            if getattr(CONFIG, "active_profile", "") == WII_REAL_PROFILE:
                manager.start()
                manager.sync(getattr(self, "current_controllers", None) or [])
            elif manager.active:
                manager.stop()
        except Exception:
            logger.exception("Virtual Wii Remote update failed")

    def on_quit(self, *args, **kwargs):
        if getattr(self, "_romm", None) is not None:
            self._romm.close()
        manager = getattr(self, "_wiimotes", None)
        if manager is not None:
            try:
                manager.stop()
            except Exception:
                logger.exception("Removing the virtual Wii Remotes failed")
        return super().on_quit(*args, **kwargs)

    # ------------------------------------------------------ mouse mode combo
    @staticmethod
    def _combo_held(buttons):
        """The action whose two buttons are both held, or None."""
        for action, a, b in COMBO_ACTIONS:
            if (buttons & a) and (buttons & b):
                return action
        return None

    @staticmethod
    def _joycon_side(c):
        try:
            if c.is_joycon_left():
                return "left"
            if c.is_joycon_right():
                return "right"
        except Exception:
            pass
        return None

    def _poll_mouse_combo(self):
        """Watch every controller for a 3-second SL + SR hold, and for the
        C/Capture + SL + SR sideways hotkey."""
        if getattr(self, "is_quitting", False):
            return
        try:
            now = time.monotonic()
            seen = set()
            pads = [(vc, c) for vc in list(getattr(self, "current_controllers", None) or []) if vc is not None
                    for c in list(getattr(vc, "controllers", None) or []) if c is not None]
            modifier = any(int(getattr(c, "_prev_idle_buttons", 0) or 0) & HOTKEY_MODIFIERS
                           for _, c in pads)
            latched = self.__dict__.setdefault("_sideways_latched", set())
            for vc, c in pads:
                buttons = int(getattr(c, "_prev_idle_buttons", 0) or 0)
                side = self._joycon_side(c)
                pair = SIDE_BUTTONS.get(side)
                both = bool(pair and buttons & pair[0] and buttons & pair[1])
                if not both:
                    latched.discard(id(c))
                elif modifier and id(c) not in latched:
                    latched.add(id(c))           # once per press; let go of SL + SR to use it again
                    self._toggle_sideways(vc, c)
            for vc, c in pads:
                    key = id(c)
                    seen.add(key)
                    if modifier or key in latched:
                        # The sideways hotkey is in use: don't start the 3-second holds.
                        self._combo_holds.pop(key, None)
                        continue
                    held = self._combo_held(int(getattr(c, "_prev_idle_buttons", 0) or 0))
                    state = self._combo_holds.get(key)
                    if not held:
                        self._combo_holds.pop(key, None)
                    elif state is None or state["action"] != held:
                        self._combo_holds[key] = {"since": now, "fired": False, "action": held}
                    elif not state["fired"] and now - state["since"] >= COMBO_HOLD_SECONDS:
                        state["fired"] = True  # once per hold; release to use it again
                        if held == "mouse":
                            self._toggle_mouse_from_controller(vc)
                        else:
                            self._toggle_nunchuk_from_controller(vc)
            for key in list(self._combo_holds):
                if key not in seen:
                    del self._combo_holds[key]
        except Exception:
            logger.debug("mouse combo poll failed", exc_info=True)
        self.root.after(COMBO_POLL_MS, self._poll_mouse_combo)

    def _toggle_mouse_from_controller(self, vc):
        if self._slim_busy:
            return
        current = self._current_mode()
        if current == "Mouse":
            target = self._mode_before_mouse
            if target not in MODE_ORDER or target == "Mouse":
                play = CONFIG.profiles.get(PLAY_PROFILE, {})
                target = "Wii" if play.get("slim_start_in_wii") else "Wii Real" if play.get(
                    "slim_start_mode") == "Wii Real" else {
                    v: k for k, v in GAME_MODES.items()}.get(
                    (play.get("driver_type"), play.get("simulation_mode")), "PS5")
        else:
            target = "Mouse"
        logger.info("SL+SR held: switching from %s to %s", current, target)
        self._on_mode_clicked(target)
        if self._current_mode() == target:
            self._play_chime(vc, rising=(target == "Mouse"))

    def _play_pattern(self, vc, frames, only=None):
        """Play [(VibrationData, seconds), ...] on every controller of this player
        (or just ``only``).

        Runs on the controllers' own event loop, so the timing doesn't depend on
        the window. Ends with an "off" frame.
        """
        from controller import VibrationData
        loop = getattr(vc, "loop", None)
        controllers = [c for c in (getattr(vc, "controllers", None) or []) if c is not None]
        if only is not None:
            controllers = [only]
        if loop is None or not controllers:
            return
        off = VibrationData(lf_amp=0, hf_amp=0)

        async def run(c):
            try:
                for v, seconds in frames:
                    await c.set_vibration(v, v, v, ignore_freq_scaling=True, pair_sustain=False)
                    await asyncio.sleep(seconds)
            finally:
                await c.set_vibration(off, off, off, ignore_freq_scaling=True, pair_sustain=False)

        for c in controllers:
            try:
                asyncio.run_coroutine_threadsafe(run(c), loop)
            except Exception:
                logger.debug("rumble pattern failed", exc_info=True)

    @staticmethod
    def _chirp_frames(rising):
        from controller import VibrationData
        bases = CHIRP_NOTE_BASES_UP if rising else tuple(reversed(CHIRP_NOTE_BASES_UP))
        step = CHIRP_SWEEP_STEP if rising else -CHIRP_SWEEP_STEP
        off = VibrationData(lf_amp=0, hf_amp=0)
        frames = []
        for base in bases:
            frames.append((VibrationData(**CHIRP_THUMP), CHIRP_THUMP_SECONDS))
            start = base if rising else base + CHIRP_SWEEP_STEP * (CHIRP_SWEEP_STEPS - 1)
            for k in range(CHIRP_SWEEP_STEPS):
                freq = min(0x1FF, max(0, start + step * k))
                frames.append((VibrationData(lf_freq=0x0E1, lf_amp=0, hf_freq=freq, hf_amp=CHIRP_HF_AMP),
                               CHIRP_SWEEP_SECONDS))
            frames.append((off, CHIRP_GAP_SECONDS))
        return frames

    def _toggle_sideways(self, vc, c):
        """C/Capture + SL + SR on a Joy-Con.

        In a pair: split it off as its own sideways controller (the other half
        stays upright). On its own: sideways <-> upright; going upright joins it
        back with a single Joy-Con of the other side if there is one."""
        side = self._joycon_side(c)
        if side is None or self._slim_busy:
            return
        slots = list(discoverer.VIRTUAL_CONTROLLERS)
        index = next((i for i, v in enumerate(slots) if v is vc), None)
        if index is None:
            return
        switch1 = getattr(vc, "mode", None) == "Switch1"

        def save(controller, mode):
            a = getattr(getattr(controller, "device", None), "address", None)
            if a:
                CONFIG.joycon_hold_mode[a] = mode

        if not vc.is_single():
            other = next((x for x in vc.controllers if x is not c), None)
            if not switch1:
                save(c, "Horizontal")
                if other is not None:
                    save(other, "Vertical")
                CONFIG.save_config()
            logger.info("Sideways hotkey: %s Joy-Con split off%s", side,
                        "" if switch1 else " as a sideways controller")
            self._play_pattern(vc, self._sideways_frames("sideways"), only=c)
            discoverer.split_controller(index)
            return
        if switch1:
            # Switch 1 mode keeps Joy-Cons upright (the game decides); just join back.
            partner = self._single_partner(slots, index, side)
            if partner is not None:
                logger.info("Sideways hotkey: Joy-Cons joined back together")
                self._play_pattern(vc, self._sideways_frames("joined"), only=c)
                discoverer.merge_controllers(index, partner)
            return
        if getattr(vc, "hold_mode", "Vertical") != "Horizontal":
            vc.hold_mode = "Horizontal"
            save(c, "Horizontal")
            CONFIG.save_config()
            logger.info("Sideways hotkey: %s Joy-Con is now sideways", side)
            self._play_pattern(vc, self._sideways_frames("sideways"), only=c)
            self._render_controllers()
            return
        partner = self._single_partner(slots, index, side)
        vc.hold_mode = "Vertical"
        save(c, "Vertical")
        if partner is not None:
            for x in getattr(slots[partner], "controllers", None) or []:
                save(x, "Vertical")
            slots[partner].hold_mode = "Vertical"
        CONFIG.save_config()
        if partner is not None:
            logger.info("Sideways hotkey: Joy-Cons joined back together")
            self._play_pattern(vc, self._sideways_frames("joined"), only=c)
            discoverer.merge_controllers(index, partner)
        else:
            logger.info("Sideways hotkey: %s Joy-Con is upright again", side)
            self._play_pattern(vc, self._sideways_frames("upright"), only=c)
            self._render_controllers()

    @staticmethod
    def _single_partner(slots, index, side):
        """Slot of a single Joy-Con of the other side, or None."""
        want = "right" if side == "left" else "left"
        for i, v in enumerate(slots):
            if i == index or v is None or not v.is_single():
                continue
            cs = [x for x in (getattr(v, "controllers", None) or []) if x is not None]
            if cs and SlimWindow._joycon_side(cs[0]) == want:
                return i
        return None

    @staticmethod
    def _sideways_frames(kind):
        """sideways: two quick high taps. upright: one low note. joined: three rising taps."""
        from controller import VibrationData
        off = VibrationData(lf_amp=0, hf_amp=0)
        thump = VibrationData(**NUNCHUK_THUMP)

        def note(code, amp=CHIRP_HF_AMP):
            return VibrationData(lf_freq=0x0E1, lf_amp=0, hf_freq=code, hf_amp=amp)
        if kind == "sideways":
            return [(thump, 0.03), (note(0x1E0), 0.05), (off, 0.05), (note(0x1E0), 0.05)]
        if kind == "upright":
            return [(thump, 0.03), (note(0x150), 0.12)]
        return [(thump, 0.03), (note(0x170), 0.04), (off, 0.03), (note(0x1A0), 0.04), (off, 0.03),
                (note(0x1D0), 0.06), (thump, 0.04)]

    def _toggle_nunchuk_from_controller(self, vc):
        """Left Joy-Con SL + SR: unplug or plug in this player's Nunchuk (Wii Real only)."""
        if self._current_mode() != "Wii Real":
            return
        manager = getattr(self, "_wiimotes", None)
        slot = next((i for i, v in enumerate(getattr(self, "current_controllers", None) or [])
                     if v is vc), None)
        if manager is None or slot is None:
            return
        plugged = manager.toggle_nunchuk(slot)
        if plugged is None:
            return
        logger.info("Player %d Nunchuk %s", slot + 1, "plugged in" if plugged else "unplugged")
        self._play_pattern(vc, self._nunchuk_frames(plugged))
        self._render_controllers()

    @staticmethod
    def _nunchuk_frames(plugged):
        """A plug-like sound: unplug = high then low note; plug in = low, high, then a snap."""
        from controller import VibrationData
        off = VibrationData(lf_amp=0, hf_amp=0)
        thump = VibrationData(**NUNCHUK_THUMP)
        low = VibrationData(lf_freq=0x0E1, lf_amp=0, hf_freq=NUNCHUK_NOTE_LOW, hf_amp=CHIRP_HF_AMP)
        high = VibrationData(lf_freq=0x0E1, lf_amp=0, hf_freq=NUNCHUK_NOTE_HIGH, hf_amp=CHIRP_HF_AMP)
        if plugged:
            return [(thump, 0.04), (low, 0.07), (off, 0.04), (high, 0.11), (off, 0.05), (thump, 0.05)]
        return [(thump, 0.04), (high, 0.07), (off, 0.04), (low, 0.14)]

    def _play_chime(self, vc, rising):
        """Three strong chirps, rising in pitch (Mouse on) or falling (Mouse off)."""
        self._play_pattern(vc, self._chirp_frames(rising))

    def _on_gyro_takeover(self, controller):
        """Called from the mouse thread when the gyro takes over from the optical sensor."""
        from controller import VibrationData
        if getattr(CONFIG, "active_profile", "") != MOUSE_PROFILE:
            return
        for vc in list(getattr(self, "current_controllers", None) or []):
            if vc is not None and controller in (getattr(vc, "controllers", None) or []):
                self._play_pattern(vc, [(VibrationData(**GYRO_TAKEOVER_TICK), GYRO_TAKEOVER_SECONDS)])
                return

    # --------------------------------------------------------- mouse settings
    def _ir_y_scale(self):
        try:
            value = float(CONFIG.profiles.get(PLAY_PROFILE, {}).get("slim_ir_y_scale", IR_Y_SCALE_DEFAULT))
        except (TypeError, ValueError):
            value = IR_Y_SCALE_DEFAULT
        return min(IR_Y_SCALE_RANGE[1], max(IR_Y_SCALE_RANGE[0], value))

    def _mouse_speed(self):
        try:
            value = float(CONFIG.profiles.get(PLAY_PROFILE, {}).get("slim_mouse_speed", MOUSE_SPEED_DEFAULT))
        except (TypeError, ValueError):
            value = MOUSE_SPEED_DEFAULT
        return min(MOUSE_SPEED_RANGE[1], max(MOUSE_SPEED_RANGE[0], value))

    def _on_mouse_speed_changed(self, _value=None):
        value = round(float(self._mouse_speed_var.get()), 1)
        controller_module.MOUSE_SPEED_SCALE = value
        CONFIG.profiles.setdefault(PLAY_PROFILE, {})["slim_mouse_speed"] = value
        self._save_soon()

    def _save_soon(self):
        """Save once a slider has been still for a moment."""
        if getattr(self, "_ir_save_job", None):
            self.root.after_cancel(self._ir_save_job)
        self._ir_save_job = self.root.after(800, CONFIG.save_config)

    def _on_ir_y_changed(self, _value=None):
        value = round(float(self._ir_y_var.get()), 1)
        controller_module.IR_MOUSE_Y_SCALE = value
        CONFIG.profiles.setdefault(PLAY_PROFILE, {})["slim_ir_y_scale"] = value
        self._save_soon()

    def _sync_cemuhook(self):
        """The motion server for Dolphin runs only in Wii mode; the mouse-side
        stick scrolls only in Mouse mode; virtual Wii Remotes exist only in Wii Real."""
        controller_module.MOUSE_SIDE_STICK_SCROLL = (
            getattr(CONFIG, "active_profile", "") == MOUSE_PROFILE)
        self._sync_wiimotes()
        try:
            if getattr(CONFIG, "active_profile", "") == WII_PROFILE:
                gui.cemuhook_server.start()
            else:
                gui.cemuhook_server.stop()
        except Exception:
            logger.exception("Could not start or stop the Cemuhook motion server")

    # ------------------------------------------------------------------- gyro
    def _on_calibrate(self):
        vcs = [vc for vc in (getattr(self, "current_controllers", None) or [])
               if vc is not None and getattr(vc, "controllers", None)]
        if not vcs:
            self._calib_label.config(text="Connect a controller first.", fg=WARN)
            return
        self._calib_btn.config(state=tk.DISABLED)

        def countdown(n, text, then):
            if n <= 0:
                then()
                return
            self._calib_label.config(text=f"{text} {n}...", fg=ACCENT)
            self.root.after(1000, lambda: countdown(n - 1, text, then))

        def done():
            self._calib_label.config(text="Calibration done.", fg=GOOD)
            self._calib_btn.config(state=tk.NORMAL)

        def run():
            for vc in vcs:
                try:
                    vc.start_calibration()
                except Exception:
                    logger.exception("Gyro calibration failed to start")
            countdown(5, "Calibrating, keep them still", done)

        countdown(3, "Put the controllers down and let go. Starting in", run)

    # ------------------------------------------------------------------ other
    def _on_chip_firmware(self):
        try:
            self.on_esp32s3_btn_clicked()
        except Exception:
            logger.exception("Chip firmware dialog failed")

    def _on_open_log(self):
        try:
            os.startfile(LOG_DIR)
        except Exception:
            logger.exception("Could not open the log folder")

    def _on_startup_toggled(self):
        self.update_startup_setting(bool(self._startup_var.get()))

    # ---------------------------------------------------------------- dolphin
    def _on_setup_dolphin(self):
        if not self.ask_centered_yes_no(
                "Set Up Dolphin",
                "This adds Wii Remote + Nunchuk profiles for players 1-4 to Dolphin, and adds "
                "this app as a motion source.\n\nClose Dolphin first, or it will undo the motion "
                "setting when it closes.\n\nContinue?"):
            return
        try:
            folders = dolphin_wii.install_profiles()
        except Exception:
            logger.exception("Dolphin setup failed")
            self.show_centered_message("Set Up Dolphin", "Setup failed. Click Open Log for details.")
            return
        if not folders:
            self.show_centered_message(
                "Set Up Dolphin",
                "Dolphin's settings folder wasn't found. Open Dolphin once, close it, and "
                "click Set Up Dolphin again.")
            return
        self.show_centered_message(
            "Set Up Dolphin",
            "Done. In Dolphin:\n\n"
            "1. Click Controllers. Set Wii Remote 1 to Emulated Wii Remote, then click Configure.\n"
            "2. Under Profile, choose \"Switch2Connect Wii P1\" and click Load. Click Close.\n"
            "3. Use P2-P4 the same way for more players.\n\n"
            "Switch this app to Wii mode before you play. Press R to recenter the pointer.")

    # ---------------------------------------------------------------- updates
    def _check_for_updates(self, silent):
        if getattr(self, "_update_checking", False):
            return
        self._update_checking = True
        if not silent:
            self._check_btn.config(text="Checking...", state=tk.DISABLED)
        result = {}

        def work():
            try:
                result["latest"] = slim_updater.latest_release()
            except Exception as exc:
                result["error"] = exc

        def finish():
            self._update_checking = False
            self._check_btn.config(text="Check for Updates", state=tk.NORMAL)
            if "error" in result:
                logger.warning("Update check failed: %s", result["error"])
                if not silent:
                    self.show_centered_message("Check for Updates",
                                               "Couldn't reach GitHub. Check your internet connection.")
                return
            latest = result.get("latest")
            current = slim_updater.parse_version(SLIM_VERSION_NUMBER)
            if latest and latest[1] > current:
                self._update_info = latest
                self._update_label.config(text=f"Version {self._version_text(latest[1])} is available.")
                self._update_btn.config(text="Update Now", state=tk.NORMAL)
                if not self._update_bar.winfo_ismapped():
                    self._update_bar.pack(fill=tk.X, pady=(self._px(8), 0), after=self._update_bar.master.winfo_children()[0])
                self._fit_slim_window()
            elif not silent:
                self.show_centered_message("Check for Updates",
                                           f"You have the newest version ({SLIM_VERSION_NUMBER}).")

        def poll():
            if thread.is_alive():
                self.root.after(300, poll)
            else:
                finish()

        thread = threading.Thread(target=work, name="slim-update-check", daemon=True)
        thread.start()
        self.root.after(300, poll)

    def _on_update_now(self):
        info = self._update_info
        if not info:
            return
        ref, version = info
        frozen = bool(getattr(sys, "frozen", False))
        if frozen:
            # The .exe updates the source folder it was built from, then rebuilds itself.
            root = slim_updater.frozen_source_root(sys.executable)
            if root is None:
                self.show_centered_message(
                    "Update", "This .exe can only update itself from the dist folder inside the "
                              "Switch2Connect-Slim folder it was built in, with SETUP SLIM.bat run "
                              "there. Opening the download page instead.")
                webbrowser.open(slim_updater.REPO_URL)
                return
            question = (f"Update to version {self._version_text(version)} now? The app downloads it, "
                        "rebuilds the .exe (a minute or two), and restarts. Your settings are kept.")
        else:
            root = APP_ROOT
            question = (f"Update to version {self._version_text(version)} now? The app will restart, "
                        "and your settings are kept.")
        if not self.ask_centered_yes_no("Update", question):
            return
        self._update_btn.config(text="Updating...", state=tk.DISABLED)
        self._update_status_text = "Downloading the update..."
        result = {}

        def work():
            try:
                outcome = slim_updater.download_and_install(ref, root)
                if outcome["requirements_changed"]:
                    self._update_status_text = "Installing new libraries..."
                    python = slim_updater.venv_python(root) if frozen else sys.executable
                    proc = subprocess.run(
                        [python, "-m", "pip", "install", "-r", os.path.join(root, "requirements-slim.txt")],
                        cwd=root, capture_output=True, text=True, stdin=subprocess.DEVNULL,
                        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                    if proc.returncode != 0:
                        logger.error("pip install after update failed:\n%s\n%s", proc.stdout, proc.stderr)
                        result["pip_failed"] = True
                if frozen and not result.get("pip_failed"):
                    self._update_status_text = "Rebuilding the app (a minute or two)..."
                    result["new_exe"] = slim_updater.rebuild_exe(
                        root, os.path.join(LOG_DIR, "exe_build.log"))
            except Exception as exc:
                logger.exception("Update failed")
                result["error"] = exc

        def finish():
            self._update_status_text = None
            if "error" in result:
                self._update_btn.config(text="Update Now", state=tk.NORMAL)
                self._update_label.config(text="The update failed.")
                self.show_centered_message("Update", f"The update failed: {result['error']}\n\n"
                                                     "Click Open Log for details.")
                return
            if result.get("pip_failed"):
                self._update_btn.config(text="Update Now", state=tk.NORMAL)
                self._update_label.config(text="The update needs new libraries.")
                self.show_centered_message(
                    "Update", "The update was downloaded, but new libraries didn't install. "
                              "Close the app, run SETUP SLIM.bat, and try again.")
                return
            if frozen:
                try:
                    slim_updater.swap_exe_and_restart(result["new_exe"], sys.executable, os.getpid())
                except Exception:
                    logger.exception("Could not start the .exe swap helper")
                    self.show_centered_message(
                        "Update", "The new .exe is ready in the dist_update folder, but it couldn't "
                                  "be swapped in. Close the app and copy it into the dist folder.")
                    return
                self.on_quit()
            else:
                self._restart_app()

        def poll():
            text = getattr(self, "_update_status_text", None)
            if text:
                self._update_label.config(text=text)
            if thread.is_alive():
                self.root.after(300, poll)
            else:
                finish()

        thread = threading.Thread(target=work, name="slim-update", daemon=True)
        thread.start()
        self.root.after(300, poll)

    @staticmethod
    def _version_text(version):
        major, minor, patch = version
        return f"{major}.{minor}" + (f".{patch}" if patch else "")

    def _restart_app(self):
        """Start the new version (it waits for this one to close), then quit."""
        try:
            subprocess.Popen(
                [sys.executable, os.path.join(HERE, "slim.py"), "--wait-pid", str(os.getpid())],
                cwd=APP_ROOT, creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 0))
        except Exception:
            logger.exception("Could not restart the app")
            self.show_centered_message("Update", "Updated. Close the app and start it again.")
            return
        self.on_quit()

if __name__ == "__main__":
    gui.disable_power_throttling()
    win = SlimWindow()
    win.init_interface()
    win.start()
