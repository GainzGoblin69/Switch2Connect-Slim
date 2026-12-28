# Switch 2 Connect Slim - Joy-Con input turned into Wii Remote input.
#
# The pointer is a port of Dolphin's IMU pointer (Source/Core/Core/HW/WiimoteEmu:
# Dynamics.cpp EmulateIMUCursor/ComplementaryFilter, Camera.cpp GetCameraPoints,
# WiimoteEmu.cpp GetTotalTransformation; Common/Matrix.cpp), Copyright Dolphin
# Emulator Project, SPDX-License-Identifier: GPL-2.0-or-later. Used here under the
# GNU General Public License v3 or later.
#
# Axes follow the path the slim app's Wii mode already uses: Joy-Con raw motion ->
# the app's Cemuhook (DS4) axes -> Dolphin's DSU "Accel/Gyro" inputs -> Dolphin's
# IMU accelerometer/gyroscope -> the Wii Remote. So tilt and pointing behave the
# same as in Wii mode.

import math
from dataclasses import dataclass

from wiimote_device import (
    WiimoteState, NO_POINT, CAMERA_RES_X, CAMERA_RES_Y,
    BTN_LEFT, BTN_RIGHT, BTN_DOWN, BTN_UP, BTN_PLUS, BTN_TWO, BTN_ONE, BTN_B, BTN_A,
    BTN_MINUS, BTN_HOME)

TAU = 2 * math.pi

# Switch 2 controller buttons (config.SWITCH_BUTTONS)
SW = {
    "Y": 0x00000001, "X": 0x00000002, "B": 0x00000004, "A": 0x00000008,
    "R": 0x00000040, "ZR": 0x00000080, "MINUS": 0x00000100, "PLUS": 0x00000200,
    "R_STK": 0x00000400, "L_STK": 0x00000800, "HOME": 0x00001000,
    "DOWN": 0x00010000, "UP": 0x00020000, "RIGHT": 0x00040000, "LEFT": 0x00080000,
    "L": 0x00400000, "ZL": 0x00800000,
}

ACCEL_LSB_PER_G = 4096.0
# Nintendo's +-2000 dps gyro scales (the same as the engine's own fusion and PS5 output):
# Joy-Con 2 = 16.384 LSB per deg/s, Pro Controller 2 = 14.285714. (The Cemuhook output
# uses 0.0535 on purpose, to make a Switch 2 Joy-Con look like a Switch 1 Joy-Con; a Wii
# Remote needs the real rotation.)
GYRO_DPS_PER_LSB_JOYCON = 1.0 / 16.384
GYRO_DPS_PER_LSB_PRO = 1.0 / 14.285714

# Dolphin's defaults for the IMU pointer (Wii Remote > Motion Input > Point)
TOTAL_YAW = math.radians(25.0)
ACCEL_WEIGHT = 0.02
FOV_X = math.radians(42.0)
FOV_Y = math.radians(31.5)
NEUTRAL_DISTANCE = 2.0               # metres from the sensor bar
VERTICAL_OFFSET = 0.10               # metres; sensor bar below the screen
SENSOR_BAR_LED_SEPARATION = 0.2
GYRO_DEADZONE_DPS = 2.0
STICK_AS_DPAD = 0.5


# --- small vector / quaternion / matrix helpers (Dolphin's conventions) -------
def _v_len(v):
    return math.sqrt(v[0] * v[0] + v[1] * v[1] + v[2] * v[2])


def _v_norm(v):
    n = _v_len(v)
    return (v[0] / n, v[1] / n, v[2] / n) if n else (0.0, 0.0, 0.0)


def _v_cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def _v_dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


# quaternions are (w, x, y, z)
Q_IDENTITY = (1.0, 0.0, 0.0, 0.0)


def q_rotate(rad, axis):
    s = math.sin(rad / 2)
    return (math.cos(rad / 2), axis[0] * s, axis[1] * s, axis[2] * s)


def q_mul(a, b):
    aw, ax, ay, az = a
    bw, bx, by, bz = b
    return (aw * bw - ax * bx - ay * by - az * bz,
            aw * bx + ax * bw + ay * bz - az * by,
            aw * by - ax * bz + ay * bw + az * bx,
            aw * bz + ax * by - ay * bx + az * bw)


def q_conj(q):
    return (q[0], -q[1], -q[2], -q[3])


def q_normalized(q):
    n = math.sqrt(sum(c * c for c in q))
    return tuple(c / n for c in q) if n else Q_IDENTITY


def q_apply(q, v):
    r = q_mul(q_mul(q, (0.0, v[0], v[1], v[2])), q_conj(q))
    return (r[1], r[2], r[3])


def q_from_gyro(g):
    n = _v_len(g)
    return q_rotate(n, (g[0] / n, g[1] / n, g[2] / n)) if n else Q_IDENTITY


def get_yaw(q):
    v = q_apply(q_conj(q_normalized(q)), (0.0, 1.0, 0.0))
    return math.atan2(v[0], v[1])


def get_pitch(q):
    v = q_apply(q, (0.0, 0.0, 1.0))
    return math.atan2(v[1], math.hypot(v[0], v[2]))


def complementary_filter(gyro_q, accel, weight, normal=(0.0, 0.0, 1.0)):
    gyro_vec = q_apply(gyro_q, normal)
    na = _v_norm(accel)
    cos_angle = _v_dot(na, gyro_vec)
    if 0 < abs(cos_angle) < 1:
        axis = _v_norm(_v_cross(gyro_vec, na))
        return q_mul(q_rotate(math.acos(max(-1.0, min(1.0, cos_angle))) * weight, axis), gyro_q)
    return gyro_q


def m33_from_q(q):
    w, x, y, z = q
    return (1 - 2 * y * y - 2 * z * z, 2 * x * y - 2 * z * w, 2 * x * z + 2 * y * w,
            2 * x * y + 2 * z * w, 1 - 2 * x * x - 2 * z * z, 2 * y * z - 2 * x * w,
            2 * x * z - 2 * y * w, 2 * y * z + 2 * x * w, 1 - 2 * x * x - 2 * y * y)


def m44_from_m33(m):
    return (m[0], m[1], m[2], 0.0, m[3], m[4], m[5], 0.0, m[6], m[7], m[8], 0.0, 0.0, 0.0, 0.0, 1.0)


def m44_mul(a, b):
    return tuple(sum(a[r * 4 + k] * b[k * 4 + c] for k in range(4)) for r in range(4) for c in range(4))


def m44_vec(m, v):
    return tuple(sum(m[r * 4 + k] * v[k] for k in range(4)) for r in range(4))


def m44_translate(v):
    return (1.0, 0.0, 0.0, v[0], 0.0, 1.0, 0.0, v[1], 0.0, 0.0, 1.0, v[2], 0.0, 0.0, 0.0, 1.0)


def m44_perspective(fov_y, aspect, z_near, z_far):
    t = math.tan(fov_y / 2)
    m = [0.0] * 16
    m[0] = 1 / (aspect * t)
    m[5] = 1 / t
    m[10] = -(z_far + z_near) / (z_far - z_near)
    m[11] = -(2 * z_far * z_near) / (z_far - z_near)
    m[14] = -1.0
    return tuple(m)


_ROT_X_QUARTER = m44_from_m33((1.0, 0.0, 0.0, 0.0, 0.0, -1.0, 0.0, 1.0, 0.0))   # RotateX(TAU/4)
_PERSPECTIVE = m44_perspective(FOV_Y, FOV_X / FOV_Y, 0.001, 1000.0)
_CAMERA_BASE = m44_mul(_PERSPECTIVE, _ROT_X_QUARTER)


def camera_points(rotation, recentered_pitch, sensor_bar_on_top=False):
    """Dolphin's CameraLogic::GetCameraPoints for an IMU-pointed Wii Remote."""
    height = VERTICAL_OFFSET * (1 if sensor_bar_on_top else -1)
    position = (0.0, NEUTRAL_DISTANCE, -height)
    extra = m33_from_q(q_mul(rotation, q_rotate(recentered_pitch, (1.0, 0.0, 0.0))))
    transform = m44_mul(m44_from_m33(extra), m44_translate((-position[0], -position[1], -position[2])))
    view = m44_mul(_CAMERA_BASE, transform)
    points = []
    for led_x in (-SENSOR_BAR_LED_SEPARATION / 2, SENSOR_BAR_LED_SEPARATION / 2):
        p = m44_vec(view, (led_x, 0.0, 0.0, 1.0))
        if p[2] < 0 or p[3] == 0:
            points.append(NO_POINT)
            continue
        x = int((1 - p[0] / p[3]) * CAMERA_RES_X / 2)
        y = int((1 - p[1] / p[3]) * CAMERA_RES_Y / 2)
        if x < 0 or y < 0 or x >= CAMERA_RES_X or y >= CAMERA_RES_Y:
            points.append(NO_POINT)
            continue
        size = max(1, min(15, round(2.37 * (p[2] ** -0.778)))) if p[2] > 0 else 15
        points.append((x, y, size))
    return tuple(points) + (NO_POINT, NO_POINT)


# --- Joy-Con motion -> Dolphin's IMU frame ------------------------------------
def ds4_motion(accel_raw, gyro_raw, pro=False, horizontal=False, right_joycon=True):
    """Same axis conversion as the app's Cemuhook output (virtual_controller.py)."""
    base_gyro = (gyro_raw[0], -gyro_raw[1], -gyro_raw[2])
    base_accel = (-accel_raw[0], -accel_raw[1], -accel_raw[2])
    if horizontal and not pro:
        if right_joycon:
            emu_gyro = (-base_gyro[1], base_gyro[0], base_gyro[2])
            emu_accel = (-base_accel[1], base_accel[0], base_accel[2])
        else:
            emu_gyro = (base_gyro[1], -base_gyro[0], base_gyro[2])
            emu_accel = (base_accel[1], -base_accel[0], base_accel[2])
    else:
        emu_gyro, emu_accel = base_gyro, base_accel
    ds4_gyro = (emu_gyro[0], emu_gyro[2], -emu_gyro[1])
    ds4_accel = (emu_accel[0], emu_accel[2], -emu_accel[1])
    dps = GYRO_DPS_PER_LSB_PRO if pro else GYRO_DPS_PER_LSB_JOYCON
    accel_g = tuple(a / ACCEL_LSB_PER_G for a in ds4_accel)
    gyro_dps = tuple(g * dps for g in ds4_gyro)       # (pitch, yaw, roll)
    return accel_g, gyro_dps


def wiimote_accel(ds4_accel_g):
    """Dolphin's IMUAccelerometer from the DSU inputs: (Left-Right, Back-Fwd, Up-Down)."""
    ax, ay, az = ds4_accel_g
    return (ax, -az, -ay)


def wiimote_gyro_rad(ds4_gyro_dps):
    """Dolphin's IMUGyroscope from the DSU inputs: (PitchDown-Up, RollLeft-Right, YawLeft-Right)."""
    pitch, yaw, roll = ds4_gyro_dps
    k = math.pi / 180.0
    return (-pitch * k, -roll * k, -yaw * k)


def remote_motion_to_wiimote(motion, pro=False, horizontal=False):
    """(gyro_raw, accel_raw) of the remote -> (accel in g, gyro in rad/s), Wii Remote axes."""
    gyro_raw, accel_raw = motion
    accel_g, gyro_dps = ds4_motion(tuple(accel_raw), tuple(gyro_raw), pro=pro, horizontal=horizontal)
    return wiimote_accel(accel_g), wiimote_gyro_rad(gyro_dps)


def deadzoned(gyro_rad):
    """Dolphin's IMU gyroscope deadzone."""
    dz = math.radians(GYRO_DEADZONE_DPS)
    return tuple(c if abs(c) > dz else 0.0 for c in gyro_rad)


@dataclass
class _Cursor:
    rotation: tuple = Q_IDENTITY
    recentered_pitch: float = 0.0


class PointerEmulator:
    """Dolphin's EmulateIMUCursor with its default settings."""

    def __init__(self):
        self.state = _Cursor()

    def update(self, accel_wiimote, gyro_wiimote_rad, dt, recenter):
        # Dolphin's IMU gyroscope deadzone (2 deg/s per axis)
        dz = math.radians(GYRO_DEADZONE_DPS)
        g = tuple(c if abs(c) > dz else 0.0 for c in gyro_wiimote_rad)
        s = self.state
        s.rotation = q_mul(q_from_gyro((-g[0] * dt, -g[1] * dt, -g[2] * dt)), s.rotation)
        if _v_dot(accel_wiimote, accel_wiimote) > 0:
            s.rotation = complementary_filter(s.rotation, accel_wiimote, ACCEL_WEIGHT)
        yaw = get_yaw(s.rotation)
        max_yaw = TOTAL_YAW / 2
        target_yaw = max(-max_yaw, min(max_yaw, yaw))
        if recenter:
            s.recentered_pitch = get_pitch(s.rotation)
            target_yaw = 0.0
        if yaw != target_yaw:
            s.rotation = q_mul(s.rotation, q_rotate(target_yaw - yaw, (0.0, 0.0, 1.0)))
        s.rotation = q_normalized(s.rotation)
        return camera_points(s.rotation, s.recentered_pitch)


# --- building the Wii Remote state from controllers -------------------------
def _sticks_dpad(x, y):
    bits = 0
    if y > STICK_AS_DPAD:
        bits |= BTN_UP
    if y < -STICK_AS_DPAD:
        bits |= BTN_DOWN
    if x > STICK_AS_DPAD:
        bits |= BTN_RIGHT
    if x < -STICK_AS_DPAD:
        bits |= BTN_LEFT
    return bits


class WiimoteInputBuilder:
    """Turns one player's controllers into a WiimoteState.

    Right Joy-Con (or Pro Controller) = Wii Remote; left Joy-Con = Nunchuk.
      A = A, B = ZR, 1 = Y, 2 = X, -/+/Home = -/+/Home,
      D-pad = left Joy-Con arrows or the right stick, R = recenter the pointer.
      Nunchuk: stick, C = L, Z = ZL, motion = left Joy-Con motion.
    """

    def __init__(self):
        self.pointer = PointerEmulator()
        self._last_time = None

    def build(self, remote, nunchuk, now, remote_is_pro=False, horizontal=False,
              remote_motion=None, nunchuk_motion=None):
        """remote/nunchuk: controller objects (or None). now: seconds.
        remote_motion/nunchuk_motion: (gyro_raw, accel_raw) from the motion timeline;
        if missing, the controller's last packet is used."""
        dt = 0.005 if self._last_time is None else max(0.0, min(0.05, now - self._last_time))
        self._last_time = now
        state = WiimoteState()
        rbtn = int(getattr(remote, "_prev_idle_buttons", 0) or 0) if remote is not None else 0
        lbtn = int(getattr(nunchuk, "_prev_idle_buttons", 0) or 0) if nunchuk is not None else 0
        b = 0
        if rbtn & SW["A"]:
            b |= BTN_A
        if rbtn & SW["ZR"]:
            b |= BTN_B
        if rbtn & SW["Y"]:
            b |= BTN_ONE
        if rbtn & SW["X"]:
            b |= BTN_TWO
        if (rbtn | lbtn) & SW["MINUS"]:
            b |= BTN_MINUS
        if rbtn & SW["PLUS"]:
            b |= BTN_PLUS
        if rbtn & SW["HOME"]:
            b |= BTN_HOME
        arrows = lbtn if nunchuk is not None else rbtn     # Pro Controller has its own d-pad
        for sw, wm in (("UP", BTN_UP), ("DOWN", BTN_DOWN), ("LEFT", BTN_LEFT), ("RIGHT", BTN_RIGHT)):
            if arrows & SW[sw]:
                b |= wm
        data = getattr(remote, "last_input_data", None) if remote is not None else None
        if data is not None:
            rs = getattr(data, "right_stick", (0.0, 0.0)) or (0.0, 0.0)
            try:
                b |= _sticks_dpad(float(rs[0]), float(rs[1]))
            except (TypeError, ValueError):
                pass
        if remote_motion is None and data is not None:
            remote_motion = (tuple(data.gyroscope), tuple(data.accelerometer))
        if remote_motion is not None:
            wa, gyro = remote_motion_to_wiimote(remote_motion, remote_is_pro, horizontal)
            state.accel_g = wa
            state.gyro_rad = deadzoned(gyro)
            state.camera_points = self.pointer.update(wa, gyro, dt, bool(rbtn & SW["R"]))
        state.buttons = b
        if nunchuk is not None:
            state.nunchuk = True
            ndata = getattr(nunchuk, "last_input_data", None)
            if ndata is not None:
                ls = getattr(ndata, "left_stick", (0.0, 0.0)) or (0.0, 0.0)
                try:
                    state.nunchuk_stick = (float(ls[0]), float(ls[1]))
                except (TypeError, ValueError):
                    pass
            if nunchuk_motion is None and ndata is not None:
                nunchuk_motion = (tuple(ndata.gyroscope), tuple(ndata.accelerometer))
            if nunchuk_motion is not None:
                n_accel, _ = ds4_motion(tuple(nunchuk_motion[1]), tuple(nunchuk_motion[0]),
                                        horizontal=horizontal, right_joycon=False)
                state.nunchuk_accel_g = wiimote_accel(n_accel)
            state.nunchuk_c = bool(lbtn & SW["L"])
            state.nunchuk_z = bool(lbtn & SW["ZL"])
        return state


class GyroScaleCheck:
    """Checks the gyro scale against gravity: while the controller turns with no
    other acceleration, gravity (seen by the accelerometer) must turn by the same
    angle the gyro reports. ratio() ~ 1.0 means the scale is right."""

    MIN_RATE = math.radians(40)
    MAX_RATE = math.radians(500)

    def __init__(self):
        self._prev = None
        self.num = self.den = 0.0
        self.count = 0
        self.w_num = self.w_den = 0.0
        self.w_count = 0

    def add(self, accel_g, gyro_rad, dt):
        n = math.sqrt(_v_dot(accel_g, accel_g))
        prev, self._prev = self._prev, (accel_g, gyro_rad, n)
        if prev is None or dt <= 0 or not (0.97 < n < 1.03 and 0.97 < prev[2] < 1.03):
            return
        rate = math.sqrt(_v_dot(gyro_rad, gyro_rad))
        if not (self.MIN_RATE < rate < self.MAX_RATE):
            return
        g0 = _v_norm(prev[0])
        g1 = _v_norm(accel_g)
        w = tuple((a + b) * 0.5 for a, b in zip(prev[1], gyro_rad))
        # A world-fixed vector seen from the controller turns the other way: dg = g x w dt.
        u = tuple(c * dt for c in _v_cross(g0, w))
        dg = tuple(b - a for a, b in zip(g0, g1))
        self.num += _v_dot(dg, u)
        self.den += _v_dot(u, u)
        self.count += 1
        self.w_num += _v_dot(dg, u)
        self.w_den += _v_dot(u, u)
        self.w_count += 1

    def take_window(self):
        """Like ratio(), for the samples since the last call."""
        r = (self.w_num / self.w_den, self.w_count) if self.w_count >= 100 and self.w_den > 0 else (None, self.w_count)
        self.w_num = self.w_den = 0.0
        self.w_count = 0
        return r

    def ratio(self):
        """(measured / assumed scale, samples used), or (None, n) without enough data."""
        if self.count < 200 or self.den <= 0:
            return None, self.count
        return self.num / self.den, self.count
