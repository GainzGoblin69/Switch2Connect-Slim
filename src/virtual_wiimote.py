# Switch 2 Connect Slim - a virtual "real" Wii Remote for Dolphin.
# Copyright (C) 2026 GainzGoblin69. Part of a modified version of Switch 2 Connect
# by TommyWabg. Licensed under the GNU General Public License v3 or later.
#
# Creates a USB HID device with the Wii Remote's IDs (057E:0306) and HID descriptor
# through the WinUHid driver. Dolphin's "Real Wii Remote" scanner accepts any HID
# device with those IDs (WiimoteReal/IOWin.cpp: IsKnownDeviceId), the same way it
# accepts Wii Remotes on a Mayflash DolphinBar, then talks to it with plain
# ReadFile/WriteFile. wiimote_device.WiimoteDevice answers like a real Wii Remote;
# wiimote_input.WiimoteInputBuilder supplies the player's Joy-Con input.

import asyncio
import ctypes
import logging
import threading
import time

import winuhid_client as wu
from wiimote_device import WiimoteDevice, hid_report_descriptor
from wiimote_input import GyroScaleCheck, WiimoteInputBuilder, deadzoned, remote_motion_to_wiimote
from motion_timeline import MotionHub

logger = logging.getLogger("slim.wiimote")

WIIMOTE_VID = 0x057E
WIIMOTE_PID = 0x0306
UPDATE_HZ = 200            # protocol updates (Dolphin's Wii Remote rate): timers, reads, acks
DATA_HZ = 1000             # data reports with the newest motion
# Dolphin's Real Wii Remote mode reads at most one report per update and keeps only
# the newest; its updates come in bunches. A 1000/s stream of reports, each with the
# motion at that moment, means every update reads the current motion (the same way
# Dolphin's own emulated Wii Remote samples its motion input), and a report it skips
# loses nothing. Late protocol updates are caught up (up to this many) without
# extra data reports.
MAX_CATCH_UP_TICKS = 20
RATE_LOG_SECONDS = 30.0
# Raw Joy-Con motion for every controller (fed from controller.RAW_IMU_CALLBACK).
MOTION_HUB = MotionHub()


class _HighResSleeper:
    """Windows 10+ high-resolution waitable timer: sleeps of well under 1 ms."""

    def __init__(self):
        self.handle = None
        try:
            k32 = ctypes.windll.kernel32
            k32.CreateWaitableTimerExW.restype = ctypes.c_void_p
            k32.CreateWaitableTimerExW.argtypes = (ctypes.c_void_p, ctypes.c_wchar_p,
                                                   ctypes.c_uint32, ctypes.c_uint32)
            k32.SetWaitableTimer.argtypes = (ctypes.c_void_p, ctypes.POINTER(ctypes.c_longlong),
                                             ctypes.c_long, ctypes.c_void_p, ctypes.c_void_p,
                                             ctypes.c_int)
            k32.WaitForSingleObject.argtypes = (ctypes.c_void_p, ctypes.c_uint32)
            k32.CloseHandle.argtypes = (ctypes.c_void_p,)
            CREATE_WAITABLE_TIMER_HIGH_RESOLUTION, TIMER_ALL_ACCESS = 0x2, 0x1F0003
            h = k32.CreateWaitableTimerExW(None, None, CREATE_WAITABLE_TIMER_HIGH_RESOLUTION,
                                           TIMER_ALL_ACCESS)
            if h:
                self.k32, self.handle = k32, h
        except Exception:
            self.handle = None

    def sleep(self, seconds):
        if self.handle is None:
            return False
        due = ctypes.c_longlong(-max(1, int(seconds * 1e7)))    # relative, 100 ns units
        if not self.k32.SetWaitableTimer(self.handle, ctypes.byref(due), 0, None, None, 0):
            return False
        self.k32.WaitForSingleObject(self.handle, 0xFFFFFFFF)
        return True

    def close(self):
        if self.handle is not None:
            try:
                self.k32.CloseHandle(self.handle)
            except Exception:
                pass
            self.handle = None


def _set_timer_resolution(on):
    """Ask Windows for 1 ms timer accuracy (its default rounds waits up to ~15.6 ms)."""
    try:
        winmm = ctypes.windll.winmm
        (winmm.timeBeginPeriod if on else winmm.timeEndPeriod)(1)
        return True
    except Exception:
        return False
RUMBLE_REFRESH_SECONDS = 0.1


def driver_available():
    return getattr(wu, "_winuhid", None) is not None


class _HidDevice:
    """One WinUHid device that looks like a Wii Remote."""

    def __init__(self, slot, on_output):
        self.device = None
        self._lock = threading.Lock()
        self._on_output = on_output
        raw = hid_report_descriptor()
        self._descriptor = (ctypes.c_ubyte * len(raw)).from_buffer_copy(raw)
        lib = wu._winuhid
        if lib is None:
            raise RuntimeError("The WinUHid driver isn't loaded.")
        config = wu.WINUHID_DEVICE_CONFIG()
        config.SupportedEvents = wu.WINUHID_EVENT_WRITE_REPORT
        config.VendorID = WIIMOTE_VID
        config.ProductID = WIIMOTE_PID
        config.VersionNumber = 0x0100
        config.ReportDescriptorLength = len(raw)
        config.ReportDescriptor = ctypes.cast(self._descriptor, ctypes.c_void_p)
        config.ContainerId = wu.GUID()
        config.InstanceID = f"SWITCH2CONNECT_WIIMOTE_{slot + 1}"
        config.HardwareIDs = None
        config.ReadReportPeriodUs = 0
        device = lib.WinUHidCreateDevice(ctypes.byref(config))
        if not device:
            raise RuntimeError(f"Creating the virtual Wii Remote failed (error {ctypes.GetLastError()}).")
        self.device = device
        # Keep a reference: the driver calls this from its own thread.
        self._callback = wu.WINUHID_EVENT_CALLBACK(self._event)
        if not lib.WinUHidStartDevice(device, self._callback, None):
            error = ctypes.GetLastError()
            self.close()
            raise RuntimeError(f"Starting the virtual Wii Remote failed (error {error}).")

    def _event(self, _context, device, event_ptr):
        try:
            event = event_ptr.contents
            if event.Type == wu.WINUHID_EVENT_WRITE_REPORT:
                length = min(int(event.u.Write.DataLength), 1024)
                data = bytes(event.u.Write.Data[:length])
                # Numbered reports arrive as report ID + data.
                if not data or data[0] != event.ReportId:
                    data = bytes((event.ReportId,)) + data
                wu._winuhid.WinUHidCompleteWriteEvent(device, event_ptr, True)
                self._on_output(data)
            # Only write events are requested from the driver.
        except Exception:
            logger.exception("Virtual Wii Remote event failed")

    def submit(self, report):
        with self._lock:
            if not self.device:
                return False
            buf = (ctypes.c_ubyte * len(report)).from_buffer_copy(report)
            return bool(wu._winuhid.WinUHidSubmitInputReport(self.device, ctypes.byref(buf), len(report)))

    def close(self):
        with self._lock:
            device, self.device = self.device, None
        if device:
            wu._winuhid.WinUHidDestroyDevice(device)   # stops the device first


class VirtualWiimote:
    """One player's virtual Wii Remote: device, protocol model and 200 Hz loop."""

    def __init__(self, slot, vc, nunchuk_plugged=True):
        self.ticks = 0
        self.data_reports = 0
        self._state = None
        self._remote_info = (None, False, False)
        self.scale_check = GyroScaleCheck()
        self._sleeper = _HighResSleeper()
        self.slot = slot
        self.vc = vc
        self.nunchuk_plugged = nunchuk_plugged   # False = "unplugged" by the player
        self.model = WiimoteDevice(rumble_callback=self._on_rumble)
        self.builder = WiimoteInputBuilder()
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._rumble_on = False
        self._rumble_sent = 0.0
        self.hid = _HidDevice(slot, self._on_output)
        self.thread = threading.Thread(target=self._run, name=f"wiimote-{slot + 1}", daemon=True)
        self.thread.start()
        logger.info("Virtual Wii Remote %d created (057E:0306)", slot + 1)

    # ------------------------------------------------------------- controllers
    def _controllers(self):
        """(remote, nunchuk, remote_is_pro, horizontal) for this player."""
        vc = self.vc
        controllers = [c for c in (getattr(vc, "controllers", None) or []) if c is not None]
        right = next((c for c in controllers if _safe(c.is_joycon_right)), None)
        left = next((c for c in controllers if _safe(c.is_joycon_left)), None)
        pro = next((c for c in controllers if not _safe(c.is_joycon)), None)
        horizontal = getattr(vc, "hold_mode", "Vertical") == "Horizontal" and len(controllers) == 1
        if right is not None:
            return right, (left if self.nunchuk_plugged else None), False, horizontal
        if pro is not None:
            return pro, None, True, False
        return None, None, False, False

    # -------------------------------------------------------------------- loop
    def _on_output(self, report):
        self.model.handle_output(report)
        self._wake.set()

    def _motion(self, controller, now):
        tl = MOTION_HUB.get(controller)
        return tl.sample(now) if tl is not None else None

    def _tick(self, tick_time, send_data=True):
        try:
            remote, nunchuk, is_pro, horizontal = self._controllers()
            self._remote_info = (remote, is_pro, horizontal)
            state = self.builder.build(remote, nunchuk, tick_time, remote_is_pro=is_pro,
                                       horizontal=horizontal,
                                       remote_motion=self._motion(remote, tick_time),
                                       nunchuk_motion=self._motion(nunchuk, tick_time))
            self._state = state
            if remote is not None:
                tl = MOTION_HUB.get(remote)
                point = tl.sample(tick_time, window=0) if tl is not None else None
                if point is not None:
                    accel, gyro = remote_motion_to_wiimote(point, is_pro, horizontal)
                    self.scale_check.add(accel, gyro, 1.0 / UPDATE_HZ)
            self.model.update(state, send_data=send_data)
            if send_data:
                self.data_reports += 1
        except Exception:
            logger.debug("Wii Remote update failed", exc_info=True)
        self.ticks += 1

    def _fast_data(self, now):
        """A data report with the motion at this moment (between protocol ticks)."""
        state = self._state
        remote, is_pro, horizontal = self._remote_info
        if state is None or remote is None:
            return
        motion = self._motion(remote, now)
        if motion is not None:
            accel, gyro = remote_motion_to_wiimote(motion, is_pro, horizontal)
            state.accel_g = accel
            state.gyro_rad = deadzoned(gyro)
        if self.model.emit_data(state):
            self.data_reports += 1

    def _log_rates(self, now, since):
        span = max(1e-6, now - since)
        parts = ["%.0f updates/s, %.0f data reports/s" % (self.ticks / span, self.data_reports / span)]
        remote, nunchuk, is_pro_remote = self._controllers()[:3]
        for name, c in (("remote", remote), ("nunchuk", nunchuk)):
            tl = MOTION_HUB.get(c)
            if tl is not None:
                n, gap, unit, problem, clipped, peak = tl.take_stats()
                if problem:
                    clock = "arrival time (Joy-Con clock %s)" % problem
                elif unit is None:
                    clock = "arrival time (learning the Joy-Con clock)"
                else:
                    clock = "Joy-Con clock %.3g s/tick" % unit
                dps = 1.0 / 14.285714 if is_pro_remote and name == "remote" else 1.0 / 16.384
                parts.append("%s motion %.0f/s (max gap %.0f ms, %s, fastest turn %.0f deg/s%s)" % (
                    name, n / span, gap * 1000, clock, peak * dps,
                    ", past the gyro's limit %d times" % clipped if clipped else ""))
        ratio, used = self.scale_check.ratio()
        window, wused = self.scale_check.take_window()
        if ratio is not None:
            parts.append("gyro scale check x%.2f overall (%d samples)%s" % (
                abs(ratio), used, ", x%.2f last 30 s" % abs(window) if window is not None else ""))
        logger.info("Wii Remote %d: %s", self.slot + 1, "; ".join(parts))
        self.ticks = self.data_reports = 0

    def _run(self):
        period = 1.0 / UPDATE_HZ
        data_period = 1.0 / DATA_HZ
        next_tick = time.perf_counter()
        next_data = next_tick + data_period
        rate_since = next_tick
        while not self._stop.is_set():
            now = time.perf_counter()
            if now >= next_tick:
                behind = int((now - next_tick) / period) + 1
                if behind > MAX_CATCH_UP_TICKS:     # a long stall: don't replay it
                    next_tick = now - (MAX_CATCH_UP_TICKS - 1) * period
                    behind = MAX_CATCH_UP_TICKS
                for i in range(behind):
                    # Catch-up ticks run the protocol (timers, reads) but only the
                    # newest one sends a data report, so reports never come in a burst.
                    self._tick(next_tick if i < behind - 1 else now, send_data=(i == behind - 1))
                    self._submit_reports()
                    next_tick += period
                next_data = now + data_period
                self._refresh_rumble(now)
                if now - rate_since >= RATE_LOG_SECONDS:
                    self._log_rates(now, rate_since)
                    rate_since = now
            elif now >= next_data:
                self._fast_data(now)
                next_data = max(next_data + data_period, now + data_period * 0.5)
            self._submit_reports()
            wait = max(0.0, min(next_tick, next_data) - time.perf_counter())
            if self._wake.is_set():
                self._wake.clear()
            elif not (wait < 0.002 and self._sleeper.sleep(wait)):
                self._wake.wait(wait)
                self._wake.clear()
        self._sleeper.close()

    def _submit_reports(self):
        for report in self.model.take_reports():
            if not self.hid.submit(report):
                logger.debug("Submitting Wii Remote report 0x%02X failed", report[0])

    # ------------------------------------------------------------------ rumble
    def _on_rumble(self, on):
        self._rumble_on = bool(on)
        self._rumble_sent = 0.0
        if not on:
            self._send_vibration(False)

    def _refresh_rumble(self, now):
        if self._rumble_on and now - self._rumble_sent >= RUMBLE_REFRESH_SECONDS:
            self._rumble_sent = now
            self._send_vibration(True)

    def _send_vibration(self, on):
        try:
            from controller import VibrationData
        except Exception:
            return
        loop = getattr(self.vc, "loop", None)
        remote = self._controllers()[0]
        if loop is None or remote is None:
            return
        v = VibrationData(lf_amp=520, hf_amp=380) if on else VibrationData(lf_amp=0, hf_amp=0)
        try:
            asyncio.run_coroutine_threadsafe(
                remote.set_vibration(v, v, v, ignore_freq_scaling=True, pair_sustain=False), loop)
        except Exception:
            logger.debug("Wii Remote rumble failed", exc_info=True)

    # ------------------------------------------------------------------- close
    def close(self):
        self._stop.set()
        self._wake.set()
        if self.thread.is_alive():
            self.thread.join(timeout=1.0)
        if self._rumble_on:
            self._send_vibration(False)
        self.hid.close()
        logger.info("Virtual Wii Remote %d removed", self.slot + 1)


def _safe(fn):
    try:
        return bool(fn())
    except Exception:
        return False


class WiimoteManager:
    """Keeps one virtual Wii Remote per connected player while Wii (Real) is on."""

    def __init__(self):
        self.remotes = {}     # slot -> VirtualWiimote
        self.active = False
        self.last_error = None
        self.unplugged = set()   # slots whose Nunchuk the player unplugged

    def start(self):
        if not self.active:
            self._fine_timer = _set_timer_resolution(True)
            try:
                import controller as controller_module
                controller_module.RAW_IMU_CALLBACK = MOTION_HUB.on_packet
            except Exception:
                logger.debug("raw motion hook unavailable", exc_info=True)
        self.active = True
        self.last_error = None

    def stop(self):
        was_active = self.active
        self.active = False
        for slot in list(self.remotes):
            self._remove(slot)
        if was_active:
            try:
                import controller as controller_module
                if controller_module.RAW_IMU_CALLBACK == MOTION_HUB.on_packet:
                    controller_module.RAW_IMU_CALLBACK = None
            except Exception:
                pass
        if was_active and getattr(self, "_fine_timer", False):
            _set_timer_resolution(False)
            self._fine_timer = False

    def sync(self, controllers):
        """controllers: the app's player list (index = player slot)."""
        if not self.active:
            return
        wanted = {}
        for slot, vc in enumerate(list(controllers or [])[:4]):
            if vc is None or not getattr(vc, "controllers", None):
                continue
            has_remote = any(_safe(c.is_joycon_right) or not _safe(c.is_joycon)
                             for c in vc.controllers if c is not None)
            if has_remote:
                wanted[slot] = vc
        for slot in list(self.remotes):
            if slot not in wanted or self.remotes[slot].vc is not wanted[slot]:
                self._remove(slot)
        for slot, vc in wanted.items():
            if slot not in self.remotes:
                try:
                    self.remotes[slot] = VirtualWiimote(slot, vc, slot not in self.unplugged)
                    self.last_error = None
                except Exception as exc:
                    self.last_error = str(exc)
                    logger.exception("Couldn't create virtual Wii Remote %d", slot + 1)

    def toggle_nunchuk(self, slot):
        """Unplug or plug in a player's Nunchuk. Returns True if now plugged in,
        False if unplugged, None if that player has no virtual Wii Remote."""
        remote = self.remotes.get(slot)
        if remote is None:
            return None
        remote.nunchuk_plugged = not remote.nunchuk_plugged
        if remote.nunchuk_plugged:
            self.unplugged.discard(slot)
        else:
            self.unplugged.add(slot)
        return remote.nunchuk_plugged

    def is_nunchuk_plugged(self, slot):
        remote = self.remotes.get(slot)
        return None if remote is None else remote.nunchuk_plugged

    def _remove(self, slot):
        remote = self.remotes.pop(slot, None)
        if remote is not None:
            try:
                remote.close()
            except Exception:
                logger.exception("Closing virtual Wii Remote %d failed", slot + 1)
