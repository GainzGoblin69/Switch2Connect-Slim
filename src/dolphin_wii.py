# Switch 2 Connect Slim - Dolphin Wii Remote + Nunchuk profiles.
# Copyright (C) 2026 GainzGoblin69. Part of a modified version of Switch 2 Connect
# by TommyWabg. Licensed under the GNU General Public License v3 or later.
#
# In Wii mode the slim app shows each player as an Xbox controller (buttons and
# sticks) and sends the right Joy-Con's motion over Cemuhook/DSU on port 26760.
# These Dolphin profiles map that to an emulated Wii Remote with a Nunchuk:
#
#   Wii Remote (right Joy-Con)        Nunchuk (left Joy-Con)
#   A      = A                        Stick = left stick
#   B      = ZR                       Z     = ZL
#   1 / 2  = Y / X                    C     = L
#   - / +  = Minus / Plus             Shake = left stick click
#   Home   = Home
#   D-pad  = left Joy-Con arrows (or right stick)
#   Shake  = B
#   Pointer, tilt and swing = right Joy-Con motion; R (right bumper) recenters
#   the pointer.
#
# The Joy-Con buttons reach Dolphin by position on the Xbox pad: A -> Xbox B,
# B -> Xbox A, X -> Xbox Y, Y -> Xbox X.

import os

DSU_NAME = "Switch2Connect"
DSU_HOST = "127.0.0.1"
DSU_PORT = 26760
PROFILE_NAME = "Switch2Connect Wii P{n}"


def _profile_text(slot):
    pad = f"XInput/{slot}/Gamepad"
    dsu = f"DSUClient/{slot}/{DSU_NAME}"

    def motion(name):
        return f"`{dsu}:{name}`"

    lines = [
        "[Profile]",
        f"Device = {pad}",
        "Buttons/A = `Button B`",
        "Buttons/B = `Trigger R`",
        "Buttons/1 = `Button X`",
        "Buttons/2 = `Button Y`",
        "Buttons/- = Back",
        "Buttons/+ = Start",
        "Buttons/Home = Guide",
        "D-Pad/Up = `Pad N` | `Right Y+`",
        "D-Pad/Down = `Pad S` | `Right Y-`",
        "D-Pad/Left = `Pad W` | `Right X-`",
        "D-Pad/Right = `Pad E` | `Right X+`",
        "Shake/X = `Button A`",
        "Shake/Y = `Button A`",
        "Shake/Z = `Button A`",
        "Rumble/Motor = `Motor L` | `Motor R`",
        "Extension = Nunchuk",
        "Nunchuk/Buttons/C = `Shoulder L`",
        "Nunchuk/Buttons/Z = `Trigger L`",
        "Nunchuk/Stick/Up = `Left Y+`",
        "Nunchuk/Stick/Down = `Left Y-`",
        "Nunchuk/Stick/Left = `Left X-`",
        "Nunchuk/Stick/Right = `Left X+`",
        "Nunchuk/Shake/X = `Thumb L`",
        "Nunchuk/Shake/Y = `Thumb L`",
        "Nunchuk/Shake/Z = `Thumb L`",
        f"IMUAccelerometer/Up = {motion('Accel Up')}",
        f"IMUAccelerometer/Down = {motion('Accel Down')}",
        f"IMUAccelerometer/Left = {motion('Accel Left')}",
        f"IMUAccelerometer/Right = {motion('Accel Right')}",
        f"IMUAccelerometer/Forward = {motion('Accel Forward')}",
        f"IMUAccelerometer/Backward = {motion('Accel Backward')}",
        f"IMUGyroscope/Pitch Up = {motion('Gyro Pitch Up')}",
        f"IMUGyroscope/Pitch Down = {motion('Gyro Pitch Down')}",
        f"IMUGyroscope/Roll Left = {motion('Gyro Roll Left')}",
        f"IMUGyroscope/Roll Right = {motion('Gyro Roll Right')}",
        f"IMUGyroscope/Yaw Left = {motion('Gyro Yaw Left')}",
        f"IMUGyroscope/Yaw Right = {motion('Gyro Yaw Right')}",
        "IMUIR/Enabled = True",
        "IMUIR/Recenter = `Shoulder R`",
    ]
    return "\r\n".join(lines) + "\r\n"


def dolphin_user_dirs():
    """Dolphin's user folders on this PC: AppData (newer installs) and Documents (older)."""
    found = []
    candidates = []
    appdata = os.environ.get("APPDATA")
    if appdata:
        candidates.append(os.path.join(appdata, "Dolphin Emulator"))
    try:
        import ctypes
        from ctypes import wintypes
        buf = ctypes.create_unicode_buffer(wintypes.MAX_PATH)
        # CSIDL_PERSONAL = 5 (Documents, even when it's moved to OneDrive)
        ctypes.windll.shell32.SHGetFolderPathW(None, 5, None, 0, buf)
        if buf.value:
            candidates.append(os.path.join(buf.value, "Dolphin Emulator"))
    except Exception:
        candidates.append(os.path.join(os.path.expanduser("~"), "Documents", "Dolphin Emulator"))
    for path in candidates:
        if os.path.isdir(os.path.join(path, "Config")) and path not in found:
            found.append(path)
    return found


def _add_dsu_server(config_dir):
    """Add this app as a DSU server in Dolphin's DSUClient.ini, keeping other servers."""
    path = os.path.join(config_dir, "DSUClient.ini")
    entry = f"{DSU_NAME}:{DSU_HOST}:{DSU_PORT};"
    lines = []
    if os.path.isfile(path):
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            lines = f.read().splitlines()
    out, in_server, saw_server, saw_enabled, saw_entries = [], False, False, False, False
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            if in_server:
                if not saw_enabled:
                    out.append("Enabled = True")
                if not saw_entries:
                    out.append(f"Entries = {entry}")
            in_server = stripped.lower() == "[server]"
            saw_server = saw_server or in_server
            out.append(line)
            continue
        if in_server and "=" in line:
            key, value = [s.strip() for s in line.split("=", 1)]
            if key.lower() == "enabled":
                line, saw_enabled = "Enabled = True", True
            elif key.lower() == "entries":
                saw_entries = True
                kept = [e for e in value.split(";") if e and not e.startswith(DSU_NAME + ":")]
                line = "Entries = " + "".join(e + ";" for e in kept) + entry
        out.append(line)
    if in_server:
        if not saw_enabled:
            out.append("Enabled = True")
        if not saw_entries:
            out.append(f"Entries = {entry}")
    if not saw_server:
        out += ["[Server]", "Enabled = True", f"Entries = {entry}"]
    with open(path, "w", encoding="utf-8", newline="\r\n") as f:
        f.write("\n".join(out) + "\n")


def install_profiles():
    """Write the four Wii profiles and the DSU server to every Dolphin user folder found.

    Returns the list of Dolphin folders written to (empty if Dolphin wasn't found).
    """
    written = []
    for user_dir in dolphin_user_dirs():
        config_dir = os.path.join(user_dir, "Config")
        prof_dir = os.path.join(config_dir, "Profiles", "Wiimote")
        os.makedirs(prof_dir, exist_ok=True)
        for slot in range(4):
            name = PROFILE_NAME.format(n=slot + 1) + ".ini"
            with open(os.path.join(prof_dir, name), "w", encoding="utf-8", newline="") as f:
                f.write(_profile_text(slot))
        _add_dsu_server(config_dir)
        written.append(user_dir)
    return written
