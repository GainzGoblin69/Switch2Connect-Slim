# Switch 2 Connect Slim - the Wii Remote (and Nunchuk) as seen from the Wii.
#
# Ported from Dolphin's emulated Wii Remote (Source/Core/Core/HW/WiimoteEmu:
# EmuSubroutines.cpp, WiimoteEmu.cpp, I2CBus, Camera, Extension, Nunchuk,
# Encryption, MotionPlus; WiimoteCommon/DataReport.cpp), Copyright Dolphin Emulator Project,
# SPDX-License-Identifier: GPL-2.0-or-later. Used here under the GNU General Public
# License v3 or later, as part of a modified version of Switch 2 Connect.
#
# In Dolphin's "Real Wii Remote" mode the Wii game itself talks to the device: it
# reads calibration memory, sets report modes, sets up the IR camera and the
# extension (including the Nunchuk's encryption) and expects acknowledgements.
# This class answers all of that like a real Wii Remote Plus (MotionPlus built in)
# with a Nunchuk plugged in.
#
# Usage: feed every output report the host writes to handle_output(), call
# update(state) about 200 times a second, and send everything that
# take_reports() returns as input reports. Reports are bytes: report ID + payload.
# Thread-safe: handle_output() may run on another thread than update().

import math
import threading
import zlib
from dataclasses import dataclass

from wiimote_crypto_tables import (
    FALLBACK_SBOX_1ST_PARTY_A, FALLBACK_SBOX_1ST_PARTY_B, KEYGEN_SBOX_1ST_PARTY, SBOXES_1ST_PARTY)

# --- report IDs ---------------------------------------------------------------
RPT_RUMBLE, RPT_LED, RPT_MODE, RPT_IR_ENABLE, RPT_SPEAKER_ENABLE = 0x10, 0x11, 0x12, 0x13, 0x14
RPT_STATUS_REQ, RPT_WRITE, RPT_READ, RPT_SPEAKER_DATA, RPT_SPEAKER_MUTE, RPT_IR_ENABLE2 = (
    0x15, 0x16, 0x17, 0x18, 0x19, 0x1A)
IN_STATUS, IN_READ_REPLY, IN_ACK = 0x20, 0x21, 0x22
DATA_MODES = (0x30, 0x31, 0x32, 0x33, 0x34, 0x35, 0x36, 0x37, 0x3D, 0x3E, 0x3F)
REPORT_DISABLED = 0x00

# Payload sizes (without the report ID), as in the Wii Remote's HID descriptor.
OUTPUT_SIZES = {0x10: 1, 0x11: 1, 0x12: 2, 0x13: 1, 0x14: 1, 0x15: 1, 0x16: 21, 0x17: 6,
                0x18: 21, 0x19: 1, 0x1A: 1}
INPUT_SIZES = {0x20: 6, 0x21: 21, 0x22: 4, 0x30: 2, 0x31: 5, 0x32: 10, 0x33: 17, 0x34: 21,
               0x35: 21, 0x36: 21, 0x37: 21, 0x3D: 21, 0x3E: 21, 0x3F: 21}

# --- error codes, address spaces, i2c ----------------------------------------
ERR_OK, ERR_BUSY, ERR_INVALID_SPACE, ERR_NACK, ERR_INVALID_ADDRESS = 0, 4, 6, 7, 8
SPACE_EEPROM, SPACE_I2C, SPACE_I2C_ALT = 0, 1, 2
EEPROM_FREE_SIZE = 0x1700
EEPROM_I2C_ADDR = 0x50
CAMERA_I2C_ADDR = 0x58
EXTENSION_I2C_ADDR = 0x52

# --- buttons (core 16-bit field; low byte first on the wire) ----------------
BTN_LEFT, BTN_RIGHT, BTN_DOWN, BTN_UP, BTN_PLUS = 0x0001, 0x0002, 0x0004, 0x0008, 0x0010
BTN_TWO, BTN_ONE, BTN_B, BTN_A, BTN_MINUS, BTN_HOME = 0x0100, 0x0200, 0x0400, 0x0800, 0x1000, 0x8000
BUTTON_MASK = ~0x60E0 & 0xFFFF

# --- calibration -------------------------------------------------------------
ACCEL_ZERO_G, ACCEL_ONE_G = 0x80, 0x9A                # Wii Remote, 8-bit (x4 for 10-bit)
NUNCHUK_ACCEL_ZERO_G, NUNCHUK_ACCEL_ONE_G = 0x80, 0xB3
NUNCHUK_STICK_CENTER, NUNCHUK_STICK_GATE = 0x80, 0x60
IR_LOW_X, IR_LOW_Y, IR_HIGH_X, IR_HIGH_Y = 0x7F, 0x5D, 0x380, 0x2A2
NUNCHUK_ID = bytes((0x00, 0x00, 0xA4, 0x20, 0x00, 0x00))

# --- IR camera ---------------------------------------------------------------
CAMERA_RES_X, CAMERA_RES_Y = 1024, 768
IR_MODE_BASIC, IR_MODE_EXTENDED, IR_MODE_FULL = 1, 3, 5
CAMERA_DATA_OFFSET = 0x37      # offsetof(Register, camera_data)
CAMERA_REG_TRACKING = 0x30     # enable_object_tracking
CAMERA_REG_MODE = 0x33
CAMERA_DATA_BYTES = 36
NO_POINT = (0xFFFF, 0xFFFF, 0xFF)   # (x, y, size)


def calibration_checksum(data, checksum_bytes):
    """Fill the last checksum_bytes of data like Dolphin's UpdateCalibrationDataChecksum."""
    checksum = (0x55 + sum(data[:len(data) - checksum_bytes])) & 0xFF
    for i in range(len(data) - checksum_bytes, len(data)):
        data[i] = checksum
        checksum = (checksum + 0x55) & 0xFF
    return data


# --- extension encryption (first-party key generation) -------------------------
_ANS_TBL_1ST = (
    (0xa8, 0x77, 0xa6, 0xe0, 0xf7, 0x43), (0x5a, 0x35, 0x85, 0xe2, 0x72, 0x97),
    (0x8f, 0xb7, 0x1a, 0x62, 0x87, 0x38), (0x0d, 0x67, 0xc7, 0xbe, 0x4f, 0x3e),
    (0x20, 0x76, 0x37, 0x8f, 0x68, 0xb7), (0xa9, 0x26, 0x3f, 0x2b, 0x10, 0xe3),
    (0x30, 0x7e, 0x90, 0x0e, 0x85, 0x0a),
)


def _rotr8(value, shift):
    shift &= 7
    value &= 0xFF
    return ((value >> shift) | (value << (8 - shift))) & 0xFF


class EncryptionKey:
    def __init__(self, ft=None, sb=None):
        self.ft = list(ft or [0] * 8)
        self.sb = list(sb or [0] * 8)

    def generate_tables(self, rand, key, sbox_a, sbox_b):
        ft, sb = self.ft, self.sb
        ft[0] = sbox_a[key[4]] ^ sbox_b[rand[3]]
        ft[1] = sbox_a[key[2]] ^ sbox_b[rand[5]]
        ft[2] = sbox_a[key[5]] ^ sbox_b[rand[7]]
        ft[3] = sbox_a[key[0]] ^ sbox_b[rand[2]]
        ft[4] = sbox_a[key[1]] ^ sbox_b[rand[4]]
        ft[5] = sbox_a[key[3]] ^ sbox_b[rand[9]]
        ft[6] = sbox_a[rand[0]] ^ sbox_b[rand[6]]
        ft[7] = sbox_a[rand[1]] ^ sbox_b[rand[8]]
        sb[0] = sbox_a[key[0]] ^ sbox_b[rand[1]]
        sb[1] = sbox_a[key[5]] ^ sbox_b[rand[4]]
        sb[2] = sbox_a[key[3]] ^ sbox_b[rand[0]]
        sb[3] = sbox_a[key[2]] ^ sbox_b[rand[9]]
        sb[4] = sbox_a[key[4]] ^ sbox_b[rand[7]]
        sb[5] = sbox_a[key[1]] ^ sbox_b[rand[8]]
        sb[6] = sbox_a[rand[3]] ^ sbox_b[rand[5]]
        sb[7] = sbox_a[rand[2]] ^ sbox_b[rand[6]]

    def encrypt(self, data, addr):
        return bytes(((b - self.ft[(addr + i) % 8]) & 0xFF) ^ self.sb[(addr + i) % 8]
                     for i, b in enumerate(data))

    def decrypt(self, data, addr):
        return bytes(((b ^ self.sb[(addr + i) % 8]) + self.ft[(addr + i) % 8]) & 0xFF
                     for i, b in enumerate(data))


def _keygen_key_data(rand, idx):
    ans = _ANS_TBL_1ST[idx]
    t0 = [KEYGEN_SBOX_1ST_PARTY[r] for r in rand]
    return (
        ((_rotr8(ans[0] ^ t0[5], t0[2]) - t0[9]) & 0xFF) ^ t0[4],
        ((_rotr8(ans[1] ^ t0[1], t0[0]) - t0[5]) & 0xFF) ^ t0[7],
        ((_rotr8(ans[2] ^ t0[6], t0[8]) - t0[2]) & 0xFF) ^ t0[0],
        ((_rotr8(ans[3] ^ t0[4], t0[7]) - t0[3]) & 0xFF) ^ t0[2],
        ((_rotr8(ans[4] ^ t0[1], t0[6]) - t0[3]) & 0xFF) ^ t0[4],
        ((_rotr8(ans[5] ^ t0[7], t0[8]) - t0[5]) & 0xFF) ^ t0[9],
    )


def key_from_extension_key_data(ext_key):
    """Dolphin's KeyGen1stParty().GenerateFromExtensionKeyData (registers 0x40-0x4F)."""
    rand = tuple(reversed(ext_key[0:10]))
    key = tuple(reversed(ext_key[10:16]))
    result = EncryptionKey()
    for idx in range(7):
        if _keygen_key_data(rand, idx) == key:
            result.generate_tables(rand, key, SBOXES_1ST_PARTY[idx], SBOXES_1ST_PARTY[idx + 1])
            return result
    result.generate_tables(rand, key, FALLBACK_SBOX_1ST_PARTY_A, FALLBACK_SBOX_1ST_PARTY_B)
    result.ft = [v ^ 0x17 for v in result.ft]
    result.sb = [v ^ 0x17 for v in result.sb]
    return result


# --- i2c slaves --------------------------------------------------------------
class CameraLogic:
    """IR camera at i2c 0x58: a 256-byte register block, readable only when enabled."""

    def __init__(self):
        self.reg = bytearray(0x100)
        self.enabled = False

    def reset(self):
        self.reg = bytearray(0x100)
        self.enabled = False

    def bus_read(self, slave, addr, count):
        if slave != CAMERA_I2C_ADDR or not self.enabled:
            return None
        return bytes(self.reg[addr:min(0x100, addr + count)])

    def bus_write(self, slave, addr, data):
        if slave != CAMERA_I2C_ADDR or not self.enabled:
            return 0
        n = min(len(data), 0x100 - addr)
        self.reg[addr:addr + n] = data[:n]
        return n

    def update(self, points):
        """points: four (x, y, size) tuples; NO_POINT for an unseen LED."""
        data = bytearray(b"\xff" * CAMERA_DATA_BYTES)
        if self.reg[CAMERA_REG_TRACKING] == 0x08:
            mode = self.reg[CAMERA_REG_MODE]
            if mode == IR_MODE_BASIC:
                for i in range(2):
                    (x1, y1, _), (x2, y2, _) = points[i * 2], points[i * 2 + 1]
                    x1 &= 0x3FF; y1 &= 0x3FF; x2 &= 0x3FF; y2 &= 0x3FF
                    data[i * 5:i * 5 + 5] = bytes((
                        x1 & 0xFF, y1 & 0xFF,
                        (x2 >> 8) | ((y2 >> 8) << 2) | ((x1 >> 8) << 4) | ((y1 >> 8) << 6),
                        x2 & 0xFF, y2 & 0xFF))
            elif mode in (IR_MODE_EXTENDED, IR_MODE_FULL):
                step = 3 if mode == IR_MODE_EXTENDED else 9
                for i, (x, y, size) in enumerate(points):
                    if x >= CAMERA_RES_X:
                        continue
                    chunk = bytearray(step)
                    chunk[0], chunk[1] = x & 0xFF, y & 0xFF
                    chunk[2] = (size & 0x0F) | (((x >> 8) & 3) << 4) | (((y >> 8) & 3) << 6)
                    if mode == IR_MODE_FULL:
                        xmin, ymin = max(x - size, 0), max(y - size, 0)
                        xmax, ymax = min(x + size, CAMERA_RES_X), min(y + size, CAMERA_RES_Y)
                        chunk[3], chunk[4] = xmin & 0x7F, ymin & 0x7F
                        chunk[5], chunk[6] = xmax & 0x7F, ymax & 0x7F
                        chunk[7] = 0
                        intensity = round((xmax - xmin) * (ymax - ymin) / 8 / 8 * 6.283185307179586 / 8)
                        chunk[8] = min(0xFF, intensity)
                    data[i * step:(i + 1) * step] = chunk
        self.reg[CAMERA_DATA_OFFSET:CAMERA_DATA_OFFSET + CAMERA_DATA_BYTES] = data


class Nunchuk:
    """Nunchuk at i2c 0x52: Dolphin's EncryptedExtension register block."""

    def __init__(self):
        self.reset()

    def reset(self):
        self.reg = bytearray(0x100)
        self.reg[0xFA:0x100] = NUNCHUK_ID
        cal = bytearray((
            NUNCHUK_ACCEL_ZERO_G, NUNCHUK_ACCEL_ZERO_G, NUNCHUK_ACCEL_ZERO_G, 0x00,
            NUNCHUK_ACCEL_ONE_G, NUNCHUK_ACCEL_ONE_G, NUNCHUK_ACCEL_ONE_G, 0x00,
            NUNCHUK_STICK_CENTER + NUNCHUK_STICK_GATE, NUNCHUK_STICK_CENTER - NUNCHUK_STICK_GATE,
            NUNCHUK_STICK_CENTER,
            NUNCHUK_STICK_CENTER + NUNCHUK_STICK_GATE, NUNCHUK_STICK_CENTER - NUNCHUK_STICK_GATE,
            NUNCHUK_STICK_CENTER, 0x00, 0x00))
        self.reg[0x20:0x30] = calibration_checksum(cal, 2)
        self.key = EncryptionKey()
        self.key_dirty = True
        self.set_state(0.0, 0.0, (0.0, 0.0, 1.0), False, False)

    def set_state(self, stick_x, stick_y, accel_g, c, z):
        """Stick in -1..1, accel in g (Wii Remote axes), buttons as bools."""
        def stick(v):
            return max(0, min(255, round(NUNCHUK_STICK_CENTER + v * 0x7F)))
        span = (NUNCHUK_ACCEL_ONE_G - NUNCHUK_ACCEL_ZERO_G) * 4
        acc = [max(0, min(1023, round(NUNCHUK_ACCEL_ZERO_G * 4 + a * span))) for a in accel_g]
        buttons = 0x03                         # bit0 Z, bit1 C; 0 = pressed
        if z:
            buttons &= ~0x01
        if c:
            buttons &= ~0x02
        buttons |= (acc[0] & 3) << 2 | (acc[1] & 3) << 4 | (acc[2] & 3) << 6
        self.reg[0:6] = bytes((stick(stick_x), stick(stick_y),
                               acc[0] >> 2, acc[1] >> 2, acc[2] >> 2, buttons))

    def bus_read(self, slave, addr, count):
        if slave != EXTENSION_I2C_ADDR:
            return None
        data = bytes(self.reg[addr:min(0x100, addr + count)])
        if self.reg[0xF0] == 0xAA:
            if self.key_dirty:
                self.key = key_from_extension_key_data(bytes(self.reg[0x40:0x50]))
                self.key_dirty = False
            data = self.key.encrypt(data, addr)
        return data

    def bus_write(self, slave, addr, data):
        if slave != EXTENSION_I2C_ADDR:
            return 0
        n = min(len(data), 0x100 - addr)
        self.reg[addr:addr + n] = data[:n]
        if addr + n > 0x40 and addr < 0x50:
            self.key_dirty = True
        return n


# --- MotionPlus ----------------------------------------------------------------
MP_INACTIVE_ADDR, MP_ACTIVE_ADDR = 0x53, 0x52
MP_PASSTHROUGH_OFFSET = 0xFE
MP_MODES = (0x04, 0x05, 0x07)          # no passthrough, Nunchuk, Classic Controller
MP_REG_CAL, MP_REG_EXT_CAL, MP_REG_CHALLENGE = 0x20, 0x40, 0x50
MP_REG_INIT, MP_REG_CHALLENGE_TYPE, MP_REG_CAL_TRIGGER = 0xF0, 0xF1, 0xF2
MP_REG_EXT_ID_4, MP_REG_CHALLENGE_STATE, MP_REG_EXT_ID_0, MP_REG_EXT_ID_5 = 0xF6, 0xF7, 0xF8, 0xF9
MP_REG_ID = 0xFA
MP_ACTIVATING, MP_PREPARING_X, MP_X_READY, MP_PREPARING_Y, MP_Y_READY = 0x00, 0x02, 0x0E, 0x14, 0x1A
MP_CAL_ZERO = 1 << 15
MP_CAL_SCALE_OFFSET = 0x4400
MP_FAST_DEGREES, MP_SLOW_DEGREES = 0x4B0, 0x10E
MP_ZERO_VALUE = MP_CAL_ZERO >> 2               # 14-bit sensor values
MP_MAX_VALUE = (1 << 14) - 1
_MP_VALUE_SCALE_DEG = math.degrees(MP_CAL_SCALE_OFFSET >> 2)
MP_SLOW_SCALE = _MP_VALUE_SCALE_DEG / MP_SLOW_DEGREES
MP_FAST_SCALE = _MP_VALUE_SCALE_DEG / MP_FAST_DEGREES
MP_SLOW_MAX_RAD_PER_SEC = (1 << 13) / MP_SLOW_SCALE
UPDATE_FREQ = 200
# Dolphin's values for the "challenge" games run with a MotionPlus.
_MP_MAGIC = int.from_bytes(b"DOLPHIN DOES WHAT NINTENDON'T.\x00", "big")
_MP_CERT_N = int(
    "67614561104116375676885818084175632651294951727285593632649596941616763967271774525888270484"
    "88546653264235848263182009106217734439508352645687684489830161")
_MP_SQRT_V = int(
    "22331959796794118515742337844101477131884013381589363004659408068948154670914705521646304758"
    "02483462872732436570235909421331424649287229820640697259759264")


def _lround(x):
    return int(math.floor(x + 0.5)) if x >= 0 else -int(math.floor(-x + 0.5))


def motion_plus_gyro(angular_velocity):
    """Dolphin's MotionPlus::GetGyroscopeData: rad/s (x=pitch, y=roll, z=yaw, right-hand
    rule, Wii Remote axes) -> ((pitch, roll, yaw) 14-bit values, (slow flags))."""
    values, slow = [], []
    for rad in angular_velocity:
        is_slow = abs(rad) < MP_SLOW_MAX_RAD_PER_SEC
        v = _lround(rad * (MP_SLOW_SCALE if is_slow else MP_FAST_SCALE))
        values.append(max(0, min(MP_MAX_VALUE, v + MP_ZERO_VALUE)))
        slow.append(is_slow)
    return tuple(values), tuple(slow)


MP_DEFAULT_GYRO = ((MP_ZERO_VALUE,) * 3, (True,) * 3)


def _set_bit(value, bit, on):
    return (value | (1 << bit)) if on else (value & ~(1 << bit))


def _nunchuk_passthrough(data):
    """Dolphin's ApplyPassthroughModifications for the Nunchuk (6 bytes, in place)."""
    b4, b5 = data[4], data[5]
    b5 = _set_bit(b5, 6, b5 >> 7 & 1)
    b5 = _set_bit(b5, 7, b4 & 1)
    b5 = _set_bit(b5, 4, b5 >> 3 & 1)
    b5 = _set_bit(b5, 3, b5 >> 1 & 1)
    b5 = _set_bit(b5, 2, b5 & 1)
    data[5] = b5


class MotionPlus:
    """The MotionPlus inside a Wii Remote Plus: Dolphin's MotionPlus. It sits on the
    extension port; the Nunchuk plugs into its own port (``self.ext``)."""

    def __init__(self, ext_port):
        self.ext_port = ext_port      # callable -> the plugged-in extension object, or None
        self.reset()

    def reset(self):
        self.reg = bytearray(0x100)
        self.timer = 0
        self.reg[MP_REG_ID:MP_REG_ID + 6] = bytes((0x00, 0x00, 0xA6, 0x20, 0x00, 0x05))
        yaw_scale = MP_CAL_ZERO - MP_CAL_SCALE_OFFSET
        roll_scale = MP_CAL_ZERO + MP_CAL_SCALE_OFFSET
        pitch_scale = MP_CAL_ZERO - MP_CAL_SCALE_OFFSET

        def block(degrees):
            out = bytearray()
            for v in (MP_CAL_ZERO, MP_CAL_ZERO, MP_CAL_ZERO, yaw_scale, roll_scale, pitch_scale):
                out += v.to_bytes(2, "big")
            return out + bytes((degrees // 6,))
        fast = block(MP_FAST_DEGREES) + bytes((0x0B,))
        slow = block(MP_SLOW_DEGREES) + bytes((0xE9,))
        crc = zlib.crc32(slow, zlib.crc32(fast))
        cal = fast + (crc >> 16).to_bytes(2, "big") + slow + (crc & 0xFFFF).to_bytes(2, "big")
        self.reg[MP_REG_CAL:MP_REG_CAL + 0x20] = cal

    # -- status
    def _ext(self):
        return self.ext_port()

    def status(self):
        if self.reg[MP_REG_ID + 2] == MP_ACTIVE_ADDR << 1:
            return "activating" if self.reg[MP_REG_CHALLENGE_STATE] == MP_ACTIVATING else "active"
        return "deactivating" if self.timer else "inactive"

    def passthrough_mode(self):
        return self.reg[MP_REG_ID + 4]

    def device_detect(self):
        st = self.status()
        if st == "inactive":
            return self._ext() is not None
        return st == "active"

    # -- i2c
    def _raw_read(self, addr, count):
        return bytes(self.reg[addr:min(0x100, addr + count)])

    def _raw_write(self, addr, data):
        n = min(len(data), 0x100 - addr)
        self.reg[addr:addr + n] = data[:n]
        return n

    def bus_read(self, slave, addr, count):
        st = self.status()
        if st == "inactive":
            if slave != MP_INACTIVE_ADDR:
                ext = self._ext()
                return ext.bus_read(slave, addr, count) if ext is not None else None
            return self._raw_read(addr, count)
        if st == "active":
            return self._raw_read(addr, count) if slave == MP_ACTIVE_ADDR else None
        return None                                  # unresponsive while switching

    def bus_write(self, slave, addr, data):
        st = self.status()
        if st == "inactive":
            if slave != MP_INACTIVE_ADDR:
                ext = self._ext()
                return ext.bus_write(slave, addr, data) if ext is not None else 0
            n = self._raw_write(addr, data)
            if addr == MP_PASSTHROUGH_OFFSET:
                self._on_passthrough_write()
            return n
        if st != "active" or slave != MP_ACTIVE_ADDR:
            return 0
        n = self._raw_write(addr, data)
        if addr == MP_REG_INIT:
            # Any write here deactivates the M+ and initializes the plugged-in extension.
            self._deactivate()
            ext = self._ext()
            if ext is not None:
                ext.bus_write(slave, addr, data)
        elif addr == MP_REG_CHALLENGE_TYPE:
            if self.reg[MP_REG_CHALLENGE_STATE] == MP_X_READY:
                ms = 30 if self.reg[MP_REG_CHALLENGE_TYPE] == 0 else 500
                self.timer = UPDATE_FREQ * ms // 1000
                self.reg[MP_REG_CHALLENGE_STATE] = MP_PREPARING_Y
        elif addr == MP_PASSTHROUGH_OFFSET:
            self._on_passthrough_write()
        return n

    def _on_passthrough_write(self):
        st = self.status()
        if self.passthrough_mode() in MP_MODES:
            if st != "active":
                self._activate()
        elif st != "inactive":
            self._deactivate()

    def _activate(self):
        self.reg[MP_REG_ID + 2] = MP_ACTIVE_ADDR << 1
        self.reg[0:21] = bytes(21)
        self.reg[MP_REG_CHALLENGE_STATE] = MP_ACTIVATING
        self.timer = UPDATE_FREQ * 20 // 1000

    def _deactivate(self):
        self.reg[MP_REG_ID + 2] = MP_INACTIVE_ADDR << 1
        self.timer = UPDATE_FREQ * 20 // 1000

    # -- per tick
    def update(self):
        if self.timer:
            self.timer -= 1
        if not self.timer and self.status() == "activating":
            self.reg[MP_REG_CHALLENGE_STATE] = MP_PREPARING_X
            self.timer = UPDATE_FREQ * 500 // 1000
        if self.status() != "active":
            return
        ext = self._ext()
        connected = ext is not None
        if connected != bool(self.reg[4] & 0x01):
            if connected:
                # The M+ sets up a newly plugged-in extension (no encryption) and copies its ID.
                ext.bus_write(MP_ACTIVE_ADDR, MP_REG_INIT, bytes((0x55,)))
                ident = ext.bus_read(MP_ACTIVE_ADDR, MP_REG_ID, 6) or bytes(6)
                self.reg[MP_REG_EXT_ID_0] = ident[0]
                self.reg[MP_REG_EXT_ID_4] = ident[4]
                self.reg[MP_REG_EXT_ID_5] = ident[5]
                cal = ext.bus_read(MP_ACTIVE_ADDR, MP_REG_CAL, 0x10) or bytes(0x10)
                self.reg[MP_REG_EXT_CAL:MP_REG_EXT_CAL + 0x10] = cal
            self.reg[4] = _set_bit(self.reg[4], 0, connected)
        if self.timer:
            return
        state = self.reg[MP_REG_CHALLENGE_STATE]
        value = None
        if state == MP_PREPARING_X:
            value = _MP_MAGIC * _MP_MAGIC % _MP_CERT_N
            self.reg[MP_REG_CHALLENGE_STATE] = MP_X_READY
        elif state == MP_PREPARING_Y:
            if self.reg[MP_REG_CHALLENGE_TYPE] == 0:
                value = _MP_MAGIC
            else:
                value = _MP_MAGIC * _MP_SQRT_V % _MP_CERT_N
            self.reg[MP_REG_CHALLENGE_STATE] = MP_Y_READY
        if value is not None:
            self.reg[MP_REG_CHALLENGE:MP_REG_CHALLENGE + 0x40] = value.to_bytes(0x40, "little")

    def prepare_input(self, gyro):
        """Fill the 6 data bytes for the next report: gyro, or (in passthrough
        modes) every other report the Nunchuk's data. gyro = motion_plus_gyro(...)."""
        if self.status() != "active":
            return
        d = bytearray(self.reg[0:6])
        ext_connected = bool(d[4] & 0x01)
        is_mp = not (d[5] >> 1 & 1)                 # alternate M+ / extension data
        if not is_mp:
            mode = self.passthrough_mode()
            got = None
            if mode in (0x05, 0x07):
                ext = self._ext()
                got = ext.bus_read(EXTENSION_I2C_ADDR, 0x00, 6) if ext is not None else None
            if got is not None and len(got) == 6:
                d = bytearray(got)
                if mode == 0x05:
                    _nunchuk_passthrough(d)
                else:
                    d[0] = _set_bit(d[0], 0, d[5] & 1)
                    d[1] = _set_bit(d[1], 0, d[5] >> 1 & 1)
                d[5] = _set_bit(d[5], 1, False)
            else:
                is_mp = True
        if is_mp:
            (pitch, roll, yaw), (pitch_slow, roll_slow, yaw_slow) = gyro
            d[0], d[1], d[2] = yaw & 0xFF, roll & 0xFF, pitch & 0xFF
            d[3] = (yaw >> 8 & 0x3F) << 2 | int(yaw_slow) << 1 | int(pitch_slow)
            d[4] = (roll >> 8 & 0x3F) << 2 | int(roll_slow) << 1
            d[5] = (pitch >> 8 & 0x3F) << 2 | 0x02
        d[4] = _set_bit(d[4], 0, ext_connected)
        d[5] = _set_bit(d[5], 0, False)
        self.reg[0:6] = d


# --- the Wii Remote ----------------------------------------------------------
@dataclass
class WiimoteState:
    """What the player is doing, already in Wii Remote terms."""
    buttons: int = 0                                  # BTN_* bits
    accel_g: tuple = (0.0, 0.0, 1.0)                  # Wii Remote axes, in g
    camera_points: tuple = (NO_POINT, NO_POINT, NO_POINT, NO_POINT)
    nunchuk: bool = False                             # is a Nunchuk plugged in
    nunchuk_stick: tuple = (0.0, 0.0)
    nunchuk_accel_g: tuple = (0.0, 0.0, 1.0)
    nunchuk_c: bool = False
    nunchuk_z: bool = False
    gyro_rad: tuple = (0.0, 0.0, 0.0)                 # Wii Remote axes, rad/s (for the MotionPlus)


@dataclass
class _ReadRequest:
    space: int = 0
    slave: int = 0
    address: int = 0
    size: int = 0


class WiimoteDevice:
    def __init__(self, rumble_callback=None, motion_plus=True):
        self._lock = threading.RLock()
        self._out = []
        self.rumble_callback = rumble_callback
        self.camera = CameraLogic()
        self.nunchuk = Nunchuk()
        self.has_motion_plus = motion_plus
        self.motion_plus = MotionPlus(lambda: self.nunchuk if self.nunchuk_attached else None)
        self.reset()

    # ----------------------------------------------------------------- state
    def reset(self):
        with self._lock:
            self.reporting_mode = 0x30
            self.continuous = False
            self.rumble = False
            self.speaker_mute = False
            self.status_buttons = 0
            self.status_leds = 0
            self.status_ir = False
            self.status_speaker = False
            self.status_extension = False     # what the last status report said
            self.nunchuk_attached = False     # what is physically plugged in
            self.read_request = _ReadRequest()
            self.eeprom = self._default_eeprom()
            self.camera.reset()
            self.nunchuk.reset()
            self.motion_plus.reset()

    @staticmethod
    def _default_eeprom():
        e = bytearray(EEPROM_FREE_SIZE)
        ir = bytearray((
            IR_LOW_X & 0xFF, IR_LOW_Y & 0xFF,
            ((IR_LOW_Y & 0x300) >> 2) | ((IR_LOW_X & 0x300) >> 4) | ((IR_LOW_Y & 0x300) >> 6)
            | ((IR_HIGH_X & 0x300) >> 8),
            IR_HIGH_X & 0xFF, IR_LOW_Y & 0xFF, IR_HIGH_X & 0xFF, IR_HIGH_Y & 0xFF,
            ((IR_HIGH_Y & 0x300) >> 2) | ((IR_HIGH_X & 0x300) >> 4) | ((IR_HIGH_Y & 0x300) >> 6)
            | ((IR_LOW_X & 0x300) >> 8),
            IR_LOW_X & 0xFF, IR_HIGH_Y & 0xFF, 0x00))
        calibration_checksum(ir, 1)
        e[0x00:0x0B] = ir
        e[0x0B:0x16] = ir
        accel = bytearray((ACCEL_ZERO_G, ACCEL_ZERO_G, ACCEL_ZERO_G, 0,
                           ACCEL_ONE_G, ACCEL_ONE_G, ACCEL_ONE_G, 0, 0, 0))
        calibration_checksum(accel, 1)
        e[0x16:0x20] = accel
        e[0x20:0x2A] = accel
        e[0x16D0:0x16E8] = bytes((
            0x00, 0x00, 0x00, 0xFF, 0x11, 0xEE, 0x00, 0x00, 0x33, 0xCC, 0x44, 0xBB,
            0x00, 0x00, 0x66, 0x99, 0x77, 0x88, 0x00, 0x00, 0x2B, 0x01, 0xE8, 0x13))
        return e

    # --------------------------------------------------------------- reports
    def _emit(self, report_id, payload):
        size = INPUT_SIZES[report_id]
        payload = bytes(payload)[:size].ljust(size, b"\x00")
        self._out.append(bytes((report_id,)) + payload)

    def take_reports(self):
        """Input reports to send to the host, oldest first."""
        with self._lock:
            out, self._out = self._out, []
        return out

    def _buttons_bytes(self):
        # Dolphin's ButtonData is a little-endian u16: first byte = d-pad and +,
        # second byte = 2, 1, B, A, - and Home.
        b = self.status_buttons & BUTTON_MASK
        return bytes((b & 0xFF, b >> 8))

    def _send_ack(self, report_id, error):
        self._emit(IN_ACK, self._buttons_bytes() + bytes((report_id, error)))

    def _extension_detect(self):
        """The extension port's detect pin (Dolphin's ExtensionPort::IsDeviceConnected)."""
        if self.has_motion_plus:
            return self.motion_plus.device_detect()
        return self.nunchuk_attached

    def _port_device(self):
        """What sits on the extension port: the MotionPlus, or the Nunchuk directly."""
        if self.has_motion_plus:
            return self.motion_plus
        return self.nunchuk if self.nunchuk_attached else None

    def _send_status(self):
        self.status_extension = self._extension_detect()
        flags = ((1 if self.status_extension else 0) << 1 | (1 if self.status_speaker else 0) << 2
                 | (1 if self.status_ir else 0) << 3 | (self.status_leds & 0x0F) << 4)
        battery = 0xC0                    # about 3/4 full; battery_low stays clear
        self._emit(IN_STATUS, self._buttons_bytes() + bytes((flags, 0, 0, battery)))

    # ------------------------------------------------------- output handling
    def handle_output(self, report):
        """One output report from the host: report ID + payload."""
        report = bytes(report)
        if len(report) < 2:
            return
        rid, data = report[0], report[1:]
        if rid not in OUTPUT_SIZES:
            return
        with self._lock:
            rumble = bool(data[0] & 1)
            if rumble != self.rumble:
                self.rumble = rumble
                if self.rumble_callback:
                    try:
                        self.rumble_callback(rumble)
                    except Exception:
                        pass
            ack = bool(data[0] & 0x02)
            enable = bool(data[0] & 0x04)
            if rid == RPT_LED:
                self.status_leds = data[0] >> 4
                if ack:
                    self._send_ack(rid, ERR_OK)
            elif rid == RPT_MODE:
                if len(data) >= 2 and data[1] in DATA_MODES:
                    self.continuous = bool(data[0] & 0x04)
                    self.reporting_mode = data[1]
                    if ack:
                        self._send_ack(rid, ERR_OK)
            elif rid == RPT_IR_ENABLE:
                self.status_ir = enable
                self.camera.enabled = enable
                if ack:
                    self._send_ack(rid, ERR_OK)
            elif rid in (RPT_IR_ENABLE2,):
                if ack:
                    self._send_ack(rid, ERR_OK)
            elif rid == RPT_SPEAKER_ENABLE:
                self.status_speaker = enable
                if ack:
                    self._send_ack(rid, ERR_OK)
            elif rid == RPT_SPEAKER_MUTE:
                self.speaker_mute = enable
                if ack:
                    self._send_ack(rid, ERR_OK)
            elif rid == RPT_STATUS_REQ:
                self._send_status()
            elif rid == RPT_WRITE:
                self._handle_write(data)
            elif rid == RPT_READ:
                self._handle_read(data)
            # RPT_SPEAKER_DATA: there is no speaker; the audio is dropped.

    def _bus_read(self, slave, addr, count):
        for dev in (self.camera, self._port_device()):
            if dev is None:
                continue
            got = dev.bus_read(slave, addr, count)
            if got:
                return got
        return b""

    def _bus_write(self, slave, addr, data):
        for dev in (self.camera, self._port_device()):
            if dev is None:
                continue
            n = dev.bus_write(slave, addr, data)
            if n:
                return n
        return 0

    def _handle_write(self, data):
        if len(data) < 21:
            data = data.ljust(21, b"\x00")
        space = (data[0] >> 2) & 0x03
        slave = data[1] >> 1
        address = (data[2] << 8) | data[3]
        size = data[4]
        payload = bytes(data[5:5 + 16])
        if size == 0 or size > 16:
            return
        error = ERR_OK
        if space == SPACE_EEPROM:
            if address + size > EEPROM_FREE_SIZE:
                error = ERR_INVALID_ADDRESS
            else:
                self.eeprom[address:address + size] = payload[:size]
        elif space in (SPACE_I2C, SPACE_I2C_ALT):
            if slave == EEPROM_I2C_ADDR:
                error = ERR_INVALID_ADDRESS
            elif self._bus_write(slave, address & 0xFF, payload[:size]) != size:
                error = ERR_NACK
        else:
            error = ERR_INVALID_SPACE
        self._send_ack(RPT_WRITE, error)

    def _handle_read(self, data):
        if len(data) < 6:
            data = data.ljust(6, b"\x00")
        if self.read_request.size:
            self._send_ack(RPT_READ, ERR_BUSY)
            return
        self.read_request = _ReadRequest(
            space=(data[0] >> 2) & 0x03, slave=data[1] >> 1,
            address=(data[2] << 8) | data[3], size=(data[4] << 8) | data[5])
        self._process_read_request()

    def _process_read_request(self):
        req = self.read_request
        count = min(16, req.size)
        if count == 0:
            return False
        reply = bytearray(16)
        error = ERR_OK
        if req.space == SPACE_EEPROM:
            if req.address + req.size > EEPROM_FREE_SIZE:
                error = ERR_INVALID_ADDRESS
            else:
                reply[:count] = self.eeprom[req.address:req.address + count]
        elif req.space in (SPACE_I2C, SPACE_I2C_ALT):
            if req.slave == EEPROM_I2C_ADDR:
                error = ERR_INVALID_ADDRESS
            else:
                got = self._bus_read(req.slave, req.address & 0xFF, count)
                if len(got) != count:
                    error = ERR_NACK
                else:
                    reply[:count] = got
        else:
            error = ERR_INVALID_SPACE
        address = req.address
        if error != ERR_OK:
            size_minus_one = 0xF
            req.size = 0
        else:
            size_minus_one = count - 1
            req.address += count
            req.size -= count
        self._emit(IN_READ_REPLY, self._buttons_bytes()
                   + bytes(((size_minus_one << 4) | error, address >> 8, address & 0xFF))
                   + bytes(reply))
        return True

    # ---------------------------------------------------------------- update
    def update(self, state: WiimoteState, send_data=True):
        """One 200 Hz tick: like Dolphin's Wiimote::Update."""
        with self._lock:
            self.status_buttons = state.buttons & BUTTON_MASK
            if state.nunchuk != self.nunchuk_attached:
                self.nunchuk_attached = state.nunchuk
                self.nunchuk.reset()
            if self.nunchuk_attached:
                self.nunchuk.set_state(state.nunchuk_stick[0], state.nunchuk_stick[1],
                                       state.nunchuk_accel_g, state.nunchuk_c, state.nunchuk_z)
            if self.has_motion_plus:
                self.motion_plus.update()
            # Extension plugged in or out: data reporting stops and a status report goes out.
            if self._extension_detect() != self.status_extension:
                self.reporting_mode = REPORT_DISABLED
                self._send_status()
                return
            if self._process_read_request():
                return
            if send_data:
                self._send_data_report(state)

    def emit_data(self, state: WiimoteState):
        """An extra data report between 200 Hz ticks, with the newest motion.

        Dolphin's Real Wii Remote mode keeps only the newest report at each of its
        (bunched-up) updates, so a fast stream of reports means every update reads
        the current motion. Skipped while the protocol needs the reports to itself."""
        with self._lock:
            if (self.reporting_mode == REPORT_DISABLED or self.reporting_mode in (0x3E, 0x3F)
                    or self.read_request.size
                    or self._extension_detect() != self.status_extension):
                return False
            self.status_buttons = state.buttons & BUTTON_MASK
            self._send_data_report(state)
            return True

    def _send_data_report(self, state):
        mode = self.reporting_mode
        if mode == REPORT_DISABLED:
            return
        size = INPUT_SIZES[mode]
        rpt = bytearray(size)
        has_core = mode != 0x3D
        if has_core:
            rpt[0:2] = self._buttons_bytes()
        span = (ACCEL_ONE_G - ACCEL_ZERO_G) * 4
        acc = [max(0, min(1023, round(ACCEL_ZERO_G * 4 + a * span))) for a in state.accel_g]
        if mode in (0x31, 0x33, 0x35, 0x37):
            rpt[2:5] = bytes((acc[0] >> 2, acc[1] >> 2, acc[2] >> 2))
            rpt[0] |= (acc[0] & 0x03) << 5
            rpt[1] |= ((acc[1] >> 1) & 1) << 5 | ((acc[2] >> 1) & 1) << 6
        elif mode == 0x3E:
            rpt[2] = acc[0] >> 2
            rpt[0] |= ((acc[2] >> 6) & 3) << 5
            rpt[1] |= ((acc[2] >> 8) & 3) << 5
        elif mode == 0x3F:
            rpt[2] = acc[1] >> 2
            rpt[0] |= ((acc[2] >> 2) & 3) << 5
            rpt[1] |= ((acc[2] >> 4) & 3) << 5
        # IR: (offset in report, length, offset in camera data)
        ir = {0x33: (5, 12, 0), 0x36: (2, 10, 0), 0x37: (5, 10, 0),
              0x3E: (3, 18, 0), 0x3F: (3, 18, 18)}.get(mode)
        if ir:
            self.camera.update(state.camera_points)
            off, length, cam_off = ir
            got = self.camera.bus_read(CAMERA_I2C_ADDR, CAMERA_DATA_OFFSET + cam_off, length)
            rpt[off:off + length] = got if got and len(got) == length else b"\xff" * length
        # Extension: (offset in report, length)
        ext = {0x32: (2, 8), 0x34: (2, 19), 0x35: (5, 16), 0x36: (12, 9), 0x37: (15, 6),
               0x3D: (0, 21)}.get(mode)
        if ext:
            off, length = ext
            if self.has_motion_plus:
                self.motion_plus.prepare_input(motion_plus_gyro(state.gyro_rad))
            got = self._bus_read(EXTENSION_I2C_ADDR, 0x00, length)
            rpt[off:off + length] = got if len(got) == length else b"\xff" * length
        self._emit(mode, rpt)
        if mode == 0x3E:
            self.reporting_mode = 0x3F
        elif mode == 0x3F:
            self.reporting_mode = 0x3E


def hid_report_descriptor():
    """The Wii Remote's HID descriptor: only report IDs and lengths, vendor usage."""
    d = bytearray((0x05, 0x01, 0x09, 0x05, 0xA1, 0x01))
    for rid, size in sorted(OUTPUT_SIZES.items()):
        d += bytes((0x85, rid, 0x15, 0x00, 0x26, 0xFF, 0x00, 0x75, 0x08, 0x95, size,
                    0x06, 0x00, 0xFF, 0x09, 0x01, 0x91, 0x00))
    for rid, size in sorted(INPUT_SIZES.items()):
        d += bytes((0x85, rid, 0x15, 0x00, 0x26, 0xFF, 0x00, 0x75, 0x08, 0x95, size,
                    0x06, 0x00, 0xFF, 0x09, 0x01, 0x81, 0x00))
    d.append(0xC0)
    return bytes(d)
