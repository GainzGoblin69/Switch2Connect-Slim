# Switch 2 Connect Slim - a smooth timeline of each Joy-Con's raw motion.
#
# The Joy-Cons send motion about 65-130 times a second, and packets reach the PC
# with jitter (gaps up to ~30 ms). A Wii Remote Plus game reads the rotation speed
# 200 times a second and adds it up, so holding "the newest packet" adds or drops
# rotation whenever packets bunch up. This keeps every raw sample, puts it on the
# Joy-Con's own clock (mapped to the PC clock), and answers "what was the motion at
# time t" by interpolating between samples, a little behind live (DELAY seconds) so
# the next sample has usually arrived.
#
# Samples are the raw sensor values (gyro minus the calibration offset), taken
# before the original engine's gyro fusion/compensation, so they are the real
# motion of the controller. Part of a modified version of Switch 2 Connect
# (GPL-3.0).

import threading
import time
from collections import deque

DELAY = 0.006                # seconds behind live (covers most Bluetooth jitter)
# The gyro is averaged over one video frame. Dolphin runs its ~3.3 Wii Remote updates
# per frame in a quick bunch and counts each as 5 ms, so whatever moments it reads,
# a frame-long average adds up to exactly that frame's rotation. (An average never
# changes the total rotation, only spreads it.)
GYRO_WINDOW = 1.0 / 59.94
HISTORY_SECONDS = 0.5
# Joy-Con timestamp units we recognize (seconds per tick).
KNOWN_UNITS = (1e-6, 1e-5, 1e-4, 1e-3, 1.0 / 32768, 1.0 / 48000)
UNIT_LEARN_SECONDS = 1.0
GYRO_LIMIT_RAW = 32000        # +-2000 deg/s: the gyro can't measure past this
OFFSET_LEAK_PER_SECOND = 0.0005   # lets the clock offset follow slow drift
# A timestamp that doesn't move forward (a repeated packet, a hiccup) is skipped;
# only if this many of the last 200 packets are bad is the Joy-Con clock given up.
MAX_BAD_STEPS = 20


def _lerp(a, b, f):
    return tuple(x + (y - x) * f for x, y in zip(a, b))


class _ClockMap:
    """Maps the Joy-Con's u32 timestamp to the PC's perf_counter clock.

    The unit is learned from the first second of packets. The offset follows the
    earliest-arriving packets (least Bluetooth delay), so the mapped times keep the
    Joy-Con's own even spacing instead of the arrival jitter."""

    def __init__(self):
        self.reset()

    def reset(self):
        self.unit = None
        self.offset = None
        self._first = None          # (host, dev_unwrapped)
        self._last_dev = None
        self._dev_unwrapped = 0
        self._last_host = None
        self.failed = False
        self.reason = None
        self._recent = deque(maxlen=200)    # True = bad step
        self._pending = None

    def map(self, host, dev):
        if self.failed or dev is None:
            return host
        dev = int(dev) & 0xFFFFFFFF
        if self._last_dev is None:
            self._dev_unwrapped = dev
        else:
            step = (dev - self._last_dev) & 0xFFFFFFFF
            limit = 0x80000000 if self.unit is None else max(1, int(0.5 / self.unit))
            if step == 0 or step > limit:
                # Not moving forward, or a jump of over half a second. A real pause is
                # followed once the next stamp carries on from it; anything else is skipped.
                pending, self._pending = self._pending, dev
                if pending is not None and step != 0 and 0 < ((dev - pending) & 0xFFFFFFFF) <= limit:
                    self._last_dev = dev
                    self._dev_unwrapped += step
                    self.offset = None                 # re-anchor to the PC clock
                    self._pending = None
                    self._recent.append(False)
                    return None
                self._recent.append(True)
                if sum(self._recent) > MAX_BAD_STEPS:
                    self._bad("repeated" if step == 0 else "jumping")
                return None
            self._pending = None
            self._recent.append(False)
            self._dev_unwrapped += step
        self._last_dev = dev
        if self._first is None:
            self._first = (host, self._dev_unwrapped)
        if self.unit is None:
            span_host = host - self._first[0]
            span_dev = self._dev_unwrapped - self._first[1]
            if span_host < UNIT_LEARN_SECONDS or span_dev <= 0:
                return host
            measured = span_host / span_dev
            best = min(KNOWN_UNITS, key=lambda u: abs(measured / u - 1))
            if abs(measured / best - 1) < 0.08:
                self.unit = best
            elif 0 < measured < 1:
                self.unit = measured
            else:
                self._bad("unknown unit")
                return host
        mapped = self._dev_unwrapped * self.unit
        if self.offset is None:
            self.offset = host - mapped
        else:
            if self._last_host is not None:
                self.offset += OFFSET_LEAK_PER_SECOND * max(0.0, host - self._last_host)
            self.offset = min(self.offset, host - mapped)
            if host - (mapped + self.offset) > 0.25:   # clock jumped: start over
                self.offset = host - mapped
        self._last_host = host
        return mapped + self.offset

    def _bad(self, reason):
        self.failed = True
        self.reason = reason


class MotionTimeline:
    """Raw motion history for one controller."""

    def __init__(self):
        self._lock = threading.Lock()
        self._samples = deque()       # (t, gyro_raw, accel_raw)
        self.clock = _ClockMap()
        self.received = 0
        self.max_gap = 0.0
        self.clipped = 0
        self.peak_raw = 0
        self._last_arrival = None

    def push(self, dev_time, gyro_raw, accel_raw, host=None, gyro_untouched=None):
        host = time.perf_counter() if host is None else host
        with self._lock:
            peak = max(abs(v) for v in (gyro_untouched or gyro_raw))
            self.peak_raw = max(self.peak_raw, peak)
            if peak >= GYRO_LIMIT_RAW:
                self.clipped += 1
            if self._last_arrival is not None:
                self.max_gap = max(self.max_gap, host - self._last_arrival)
            self._last_arrival = host
            had_unit = self.clock.unit is not None
            t = self.clock.map(host, dev_time)
            if t is None:            # a repeated packet or a clock jump: drop this one sample
                self.received += 1
                return
            if not had_unit and self.clock.unit is not None:
                self._samples.clear()          # switching from arrival times to Joy-Con times
            if self._samples and t <= self._samples[-1][0]:
                t = self._samples[-1][0] + 1e-4
            self._samples.append((t, tuple(gyro_raw), tuple(accel_raw)))
            while self._samples and self._samples[0][0] < t - HISTORY_SECONDS:
                self._samples.popleft()
            self.received += 1

    @staticmethod
    def _index(s, t):
        lo, hi = 0, len(s) - 1
        while hi - lo > 1:
            mid = (lo + hi) // 2
            if s[mid][0] <= t:
                lo = mid
            else:
                hi = mid
        return lo

    @classmethod
    def _value(cls, s, t, k):
        """Field k (1 = gyro, 2 = accel) at time t: linear between samples, held past the ends."""
        if t >= s[-1][0]:
            return s[-1][k]
        if t <= s[0][0]:
            return s[0][k]
        lo = cls._index(s, t)
        t0, t1 = s[lo][0], s[lo + 1][0]
        return _lerp(s[lo][k], s[lo + 1][k], (t - t0) / (t1 - t0) if t1 > t0 else 1.0)

    @classmethod
    def _average(cls, s, a, b):
        """Exact average of the (linear-between-samples) gyro over [a, b]."""
        total = [0.0, 0.0, 0.0]
        edges = [a] + [x[0] for x in s if a < x[0] < b] + [b]
        for t0, t1 in zip(edges, edges[1:]):
            v0, v1 = cls._value(s, t0, 1), cls._value(s, t1, 1)
            for i in range(3):
                total[i] += (v0[i] + v1[i]) * 0.5 * (t1 - t0)
        span = b - a
        return tuple(x / span for x in total)

    def sample(self, now=None, delay=DELAY, window=GYRO_WINDOW):
        """(gyro_raw averaged over [t - window, t], accel_raw at the window's middle),
        with t = now - delay; None if there is no data yet."""
        now = time.perf_counter() if now is None else now
        t = now - delay
        with self._lock:
            s = self._samples
            if not s:
                return None
            gyro = self._average(s, t - window, t) if window > 0 else self._value(s, t, 1)
            accel = self._value(s, t - window / 2, 2)
            return gyro, accel

    def take_stats(self):
        with self._lock:
            stats = (self.received, self.max_gap, self.clock.unit,
                     self.clock.reason if self.clock.failed else None, self.clipped, self.peak_raw)
            self.received, self.max_gap, self.clipped, self.peak_raw = 0, 0.0, 0, 0
        return stats


class MotionHub:
    """Collects raw samples from every controller (called from the engine's input
    handler for each packet)."""

    def __init__(self):
        self._timelines = {}
        self._lock = threading.Lock()

    def on_packet(self, controller, input_data):
        gyro = getattr(input_data, "gyroscope", None)
        accel = getattr(input_data, "accelerometer", None)
        if gyro is None or accel is None:
            return
        bias = getattr(controller, "gyro_bias", (0.0, 0.0, 0.0)) or (0.0, 0.0, 0.0)
        try:
            g = (gyro[0] - bias[0], gyro[1] - bias[1], gyro[2] - bias[2])
            a = (accel[0], accel[1], accel[2])
        except (TypeError, IndexError):
            return
        if getattr(controller, "is_calibrating", False):
            return
        self.timeline(controller).push(getattr(input_data, "time", None), g, a,
                                       gyro_untouched=tuple(gyro))

    def timeline(self, controller):
        key = id(controller)
        with self._lock:
            tl = self._timelines.get(key)
            if tl is None:
                tl = self._timelines[key] = MotionTimeline()
            return tl

    def get(self, controller):
        if controller is None:
            return None
        with self._lock:
            return self._timelines.get(id(controller))

    def forget_missing(self, controllers):
        keep = {id(c) for c in controllers if c is not None}
        with self._lock:
            for key in list(self._timelines):
                if key not in keep:
                    del self._timelines[key]
