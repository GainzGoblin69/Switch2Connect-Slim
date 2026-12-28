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

import tkinter as tk

import gui
import discoverer
from gui import ControllerWindow, CONFIG

logger = logging.getLogger("slim")

# Controllers connect only through the chip; never through the PC's Bluetooth.
discoverer.CHIP_ONLY = True

SLIM_VERSION = "Slim 1.0 (based on v3.5)"

PLAY_PROFILE = "Slim Play"
MOUSE_PROFILE = "Slim Mouse"

# Mode name -> (virtual controller driver, emulation mode)
GAME_MODES = {
    "Switch 1": ("USBIP", "Switch1"),
    "Switch 2": ("USBIP", "Switch2"),
    "PS5": ("USBIP", "PS5"),
    "Xbox": ("WinUHid", "Xbox One"),
}
MODE_ORDER = ["Switch 1", "Switch 2", "PS5", "Xbox", "Mouse"]
MODE_HINTS = {
    "Switch 1": "Joy-Cons and Pro Controller appear as Switch 1 controllers (for emulators).",
    "Switch 2": "Controllers appear as a Switch 2 Pro Controller (for emulators).",
    "PS5": "Controllers appear as a PS5 DualSense, with gyro, rumble and haptics.",
    "Xbox": "Controllers appear as an Xbox One controller.",
    "Mouse": "Gyro moves the mouse. ZR = left click, ZL = right click, right stick also moves the mouse.",
}
CATEGORIES = ["xbox", "ps4", "ps5_winuhid", "ps5_usbip", "switch1", "switch2"]

BG = gui.background_color
BLOCK = gui.block_color
ACCENT = gui.highlight_color
TEXT = gui.text_color
GRAY = gui.button_gray
DIM = "#A0A0A0"
GOOD = "#55CC55"
WARN = "#FF8800"


def _clean_profile(profile, mouse):
    """Turn every extra mouse feature off; Mouse mode turns gyro-as-mouse on."""
    profile["change_profile_list"] = False
    profile["profile_switching_combo"] = ""
    profile["assigned_apps"] = []
    profile["djg_enabled"] = False
    profile["gyro_control_mode"] = "Mouse"
    profile["gyro_always_active"] = bool(mouse)
    profile["gyro_passthrough_mode"] = "Default"
    stored = profile.get("mode_shift_enabled")
    stored = dict(stored) if isinstance(stored, dict) else {}
    stored["Mouse"] = True  # in Mouse mode, ZR/ZL click and the right stick moves the mouse
    profile["mode_shift_enabled"] = stored
    for cat in CATEGORIES:
        data = profile.get(cat)
        if not isinstance(data, dict):
            continue
        # The defaults put "Change Profile" on the right Joy-Con's SR rail button,
        # which would cycle profiles behind the slim window's back.
        for scope in (data, data.get("in_app_gyro_mode_mappings")):
            if isinstance(scope, dict) and scope.get("srr_mapping") == "Change Profile":
                scope["srr_mapping"] = "Default"


class SlimWindow(ControllerWindow):
    # ------------------------------------------------------------------ setup
    def init_interface(self):
        self._slim_frame = None
        self._slim_busy = False
        self._prepare_profiles()
        super().init_interface()
        self._build_slim()
        self._hide_original()
        self._fit_slim_window()
        self.root.title("Switch 2 Connect Slim")
        self.root.after(1000, self._slim_tick)

    def _prepare_profiles(self):
        """Create the two profiles this window uses and start in Play mode."""
        for name, mouse in ((PLAY_PROFILE, False), (MOUSE_PROFILE, True)):
            if name not in CONFIG.profiles:
                prof = CONFIG.get_default_profile_dict()
                prof["driver_type"] = "USBIP"
                prof["simulation_mode"] = "PS5"
                CONFIG.profiles[name] = prof
            _clean_profile(CONFIG.profiles[name], mouse)
        # Always open in Play mode, so the mouse never takes over unexpectedly.
        play = CONFIG.profiles[PLAY_PROFILE]
        driver = play.get("driver_type") or "USBIP"
        emu = play.get("simulation_mode") or "PS5"
        if (driver, emu) not in GAME_MODES.values():
            driver, emu = GAME_MODES["PS5"]
            play["driver_type"], play["simulation_mode"] = driver, emu
        CONFIG.active_profile = PLAY_PROFILE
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

        self._status_label = tk.Label(f, text="Chip: looking for the ESP32-S3...", font=self._font(10),
                                      bg=BG, fg=DIM, anchor=tk.W, justify=tk.LEFT)
        self._status_label.pack(fill=tk.X, pady=(p(6), 0))

        # Controllers
        self._section("CONTROLLERS")
        self._controllers_box = tk.Frame(f, bg=BLOCK, padx=p(10), pady=p(8))
        self._controllers_box.pack(fill=tk.X)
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
                                   anchor=tk.W, justify=tk.LEFT, wraplength=p(520))
        self._mode_hint.pack(fill=tk.X, pady=(p(6), 0))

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
        self._button(orow, "Chip Firmware...", self._on_chip_firmware).pack(side=tk.LEFT)
        self._button(orow, "Open Log", self._on_open_log).pack(side=tk.LEFT, padx=(p(6), 0))
        self._startup_var = tk.BooleanVar(value=bool(getattr(CONFIG, "open_when_startup", False)))
        tk.Checkbutton(orow, text="Start with Windows", variable=self._startup_var,
                       command=self._on_startup_toggled, font=self._font(10), bg=BG, fg=TEXT,
                       selectcolor=GRAY, activebackground=BG, activeforeground=TEXT,
                       highlightthickness=0, bd=0).pack(side=tk.LEFT, padx=(p(14), 0))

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
            label.config(text="Chip not found. Plug the chip's OTG port into this PC.", fg=WARN)
            return
        status = getattr(self, "_esp32_last_rendered_status", "") or "Initializing"
        if status == "Ready":
            label.config(text="Chip: Ready", fg=GOOD)
        elif status in ("Boot",):
            label.config(text="Chip is in BOOT mode. Unplug it and plug it back in without holding BOOT.",
                         fg=WARN)
        elif status == "Error":
            label.config(text="Chip firmware needs an update. Click Chip Firmware...", fg="#FF4444")
        else:
            label.config(text=f"Chip: {status}...", fg=DIM)

    def update(self, controllers_info):
        super().update(controllers_info)
        self._hide_original()
        self._render_controllers()

    def _slim_tick(self):
        """Once a second: keep the original window hidden and the status current."""
        if getattr(self, "is_quitting", False):
            return
        try:
            self._hide_original()
            self._refresh_status()
            self._refresh_mode_buttons()
        except Exception:
            logger.debug("slim tick failed", exc_info=True)
        self.root.after(1000, self._slim_tick)

    def _render_controllers(self):
        box = getattr(self, "_controllers_box", None)
        if box is None:
            return
        for w in box.winfo_children():
            w.destroy()
        vcs = [vc for vc in (getattr(self, "current_controllers", None) or [])]
        shown = 0
        for index, vc in enumerate(vcs):
            if vc is None or not getattr(vc, "controllers", None):
                continue
            shown += 1
            names, batteries = [], []
            for c in vc.controllers:
                if c is None:
                    continue
                pid = getattr(getattr(c, "controller_info", None), "product_id", None)
                names.append(gui.CONTROLER_NAMES.get(pid, "Controller"))
                v = getattr(c, "battery_voltage", None)
                if v is not None:
                    batteries.append("High" if v > 3.25 else "Medium" if v > 3.125 else "Low")
            row = tk.Frame(box, bg=BLOCK)
            row.pack(fill=tk.X, pady=self._px(2))
            text = f"P{index + 1}   " + " + ".join(names)
            if batteries:
                text += "    Battery: " + " / ".join(batteries)
            tk.Label(row, text=text, font=self._font(10), bg=BLOCK, fg=TEXT, anchor=tk.W).pack(
                side=tk.LEFT, fill=tk.X, expand=True)
            b = self._button(row, "Disconnect", lambda i=index: self._on_disconnect(i))
            b.config(font=self._font(9), pady=self._px(2))
            b.pack(side=tk.RIGHT)
        if not shown:
            tk.Label(box, text="No controllers. Press a button on a paired controller,\n"
                               "or hold SYNC to pair a new one.",
                     font=self._font(10, bold=False), bg=BLOCK, fg=DIM, justify=tk.LEFT,
                     anchor=tk.W).pack(fill=tk.X)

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

    # ------------------------------------------------------------------- mode
    def _current_mode(self):
        if getattr(CONFIG, "active_profile", "") == MOUSE_PROFILE:
            return "Mouse"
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
        play = CONFIG.profiles.get(PLAY_PROFILE, {})
        if current == "Mouse":
            base = next((n for n, pair in GAME_MODES.items()
                         if pair == (play.get("driver_type"), play.get("simulation_mode"))), "PS5")
            hint = MODE_HINTS["Mouse"] + f" Other buttons still act as {base}."
        else:
            hint = MODE_HINTS.get(current, "")
        if self._slim_busy:
            hint = "Switching mode..."
        self._mode_hint.config(text=hint)

    def _on_mode_clicked(self, name):
        if self._slim_busy or name == self._current_mode():
            return
        self._slim_busy = True
        self._refresh_mode_buttons()
        self.root.update_idletasks()
        try:
            if name == "Mouse":
                self._enter_mouse_mode()
            else:
                self._enter_game_mode(*GAME_MODES[name])
        except Exception:
            logger.exception("Mode switch to %s failed", name)
            self.show_centered_message("Mode switch failed",
                                       f"Could not switch to {name}. Check the log for details.")
        finally:
            self._slim_busy = False
            self._sync_profiles_to_actual()
            self._refresh_mode_buttons()

    def _enter_game_mode(self, driver, emu):
        play = CONFIG.profiles[PLAY_PROFILE]
        play["driver_type"], play["simulation_mode"] = driver, emu
        if CONFIG.active_profile != PLAY_PROFILE:
            # Leaving Mouse mode. Keep Mouse on the same driver so the virtual
            # controller is reused, then switch back to Play.
            mouse = CONFIG.profiles[MOUSE_PROFILE]
            mouse["driver_type"], mouse["simulation_mode"] = (
                getattr(CONFIG, "driver_type", driver), getattr(CONFIG, "simulation_mode", emu))
            self.switch_to_profile(PLAY_PROFILE)
        else:
            # Installs a missing driver if needed (asks first), then recreates the
            # virtual controllers under the new driver and mode.
            self.apply_profile_switch()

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
        if active in (PLAY_PROFILE, MOUSE_PROFILE):
            prof = CONFIG.profiles[active]
            prof["driver_type"], prof["simulation_mode"] = actual
        if active == PLAY_PROFILE and actual not in GAME_MODES.values():
            logger.warning("Running mode %s is not one of the slim modes", actual)
        try:
            CONFIG.save_config()
        except Exception:
            logger.debug("save failed", exc_info=True)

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


if __name__ == "__main__":
    gui.disable_power_throttling()
    win = SlimWindow()
    win.init_interface()
    win.start()
