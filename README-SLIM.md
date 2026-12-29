## Turn off controllers after 10 minutes idle

The toggle next to **Start with Windows** turns a player's controllers off (the same as its **Disconnect** button) after 10 minutes with no buttons, sticks, motion or optical sensor movement. A pair counts as one player: using either Joy-Con keeps both on. A controller lying on a table or held still counts as idle. Press a button to wake them again.

## Sideways Joy-Cons (hotkey)

Hold **C** (right Joy-Con) or **Capture** (left Joy-Con), then press **SL + SR** together on a Joy-Con:
- On a paired Joy-Con: it splits off and becomes its own **sideways** controller (two quick high taps). The other Joy-Con becomes its own upright controller. Do the same on it (hold C or Capture, press its SL + SR) to make it sideways too.
- On a sideways Joy-Con: it goes back upright. If the other Joy-Con is also on its own, the two join back into one controller (three rising taps). Otherwise it just stands upright (one low note).
- Each Joy-Con remembers sideways or upright for next time.
- In Switch 1 mode the game decides how a single Joy-Con is held, so the hotkey only splits and joins.
- While C or Capture is held, the 3-second SL + SR holds (Mouse, Nunchuk) don't start.
- C and Capture are only for this hotkey: they don't send anything to the game or PC (no screenshot, no gyro calibration). Use the app's Calibrate Gyro button to calibrate.

# Switch 2 Connect Slim

A stripped-down window for Switch 2 Connect v3.5. It's for playing with the ESP32-S3 chip only.

It has:
- **Players P1-P4.** Each connected controller shows its picture in its own colors (read from the controller) and its battery, with a Disconnect button.
- **Chip status.** Controllers connect only through the chip. The PC's own Bluetooth is never used, even if it's on.
- **Connected controllers**, each with a Disconnect button.
- **Mode:** Switch 1, Switch 2, PS5, Xbox, Wii, Wii Real, or Mouse.
  - Switch 1, Switch 2 and PS5 use the USBIP driver.
  - Xbox switches to the WinUHid driver automatically. If WinUHid isn't installed, the app offers to install it.
  - Wii is for the Dolphin emulator. The right Joy-Con is the Wii Remote and the left Joy-Con is the Nunchuk. See "Wii mode in Dolphin" below.
  - Wii Real is also for Dolphin: each player shows up as a **real** Wii Remote Plus (MotionPlus built in) with a Nunchuk. See "Wii Real mode in Dolphin" below.
  - Mouse turns the gyro into a mouse: ZR is left click, ZL is right click. The stick on the Joy-Con that's moving the mouse is a scroll wheel (up/down and left/right) and doesn't move the pointer. The other buttons keep working as the controller type you were using. Click another mode to leave Mouse mode.
  - **Shortcut:** hold **SL + SR** on the **right** Joy-Con (or **GL + GR** on a Pro Controller 2) for 3 seconds to switch to Mouse mode. The controller plays three strong chirps rising in pitch. Hold them again for 3 seconds to go back to the mode you were in; the chirps fall in pitch.
  - **Joy-Con mouse sensor:** in Mouse mode you can also slide a Joy-Con on a desk like a real mouse (L/R = left click, ZL/ZR = right click). When you lift it, the gyro takes over after 1 second, with a quick buzz. If up/down moves slower than left/right, raise **Sensor up/down speed** in the MOUSE section. **Sensor speed** there speeds up or slows down the sensor only; the gyro's speed doesn't change. The MOUSE section appears only in Mouse mode. The sensor is off in every other mode, so resting a Joy-Con on a table never moves the mouse while you play.
- **Calibrate Gyro.** Put the controllers down on a flat surface, click the button, and don't touch them for about 8 seconds.
- **Check for Updates.** The app also checks by itself when it starts. When a new version is out, click **Update Now**: it downloads the new version, keeps your settings, and restarts.
- **Chip Firmware...** opens the original firmware install and repair window.
- **Start with Windows** and **Open Log**.

The app opens in your last game mode (Wii included), never in Mouse mode.

## Wii mode in Dolphin

1. Close Dolphin. In this app, click **Set Up Dolphin** once. It adds four Dolphin profiles ("Switch2Connect Wii P1" to "P4") and adds this app as a motion source in Dolphin.
2. In this app, click **Wii**. Wii mode uses the WinUHid Xbox driver, so the app offers to install it if it's missing.
3. In Dolphin, click **Controllers**. Set **Wii Remote 1** to **Emulated Wii Remote** and click **Configure**. Under **Profile**, choose **Switch2Connect Wii P1**, click **Load**, then **Close**. Use P2-P4 for more players.

Buttons:

| Wii | Joy-Con |
|---|---|
| A | A |
| B | ZR |
| 1 / 2 | Y / X |
| - / + / Home | - / + / Home |
| D-pad | left Joy-Con arrows, or right stick |
| Shake Wii Remote | B |
| Pointer, tilt, swing | move the right Joy-Con (R recenters the pointer) |
| Nunchuk stick | left stick |
| Nunchuk C / Z | L / ZL |
| Shake Nunchuk | click the left stick |

Notes:
- Motion comes from the right Joy-Con only, which is why Nunchuk shake is a button.
- If you have another Xbox-style controller plugged in, it may take Dolphin's first XInput slot. If buttons don't respond, unplug it or choose the right device at the top of Dolphin's Configure window.

## With RomM TV

If you use the RomM TV app on this PC, it picks the mode for you: **Switch 1** while you play a Switch game, and **Xbox** in its menus and for everything else. When RomM TV closes, this app goes back to the mode you were in. RomM TV also opens this app (minimized) if it isn't open.

- A mode you click yourself, or the Mouse shortcut, always wins.
- It never asks to install a driver in the middle of this. Click **Switch 1** and **Xbox** once each by hand first, so both drivers are there.
- To turn it off: RomM TV > **Settings** > **Joy-Con 2**.

## Before the first run

1. **Quit the full Switch 2 Connect app,** and turn its **Run At Startup** off. Only one app can use the chip at a time.
2. Install **Python 3.12** from https://www.python.org/downloads/ (tick "Add python.exe to PATH"). Newer Python versions won't work.
3. Double-click **SETUP SLIM.bat**. It takes a few minutes the first time.

## Running it

Double-click **RUN SLIM.bat**. A black console window opens beside the app and shows what it's doing. Leave it open while you play.

The first time, press a button on each controller. If one doesn't connect, hold its SYNC button.

Settings are saved in `config.yaml` in this folder. That's separate from the full app's settings, so the two don't affect each other.

## If something goes wrong

Click **Open Log** and send `slim.log`, or copy the text from the console window. Also say what you clicked and what happened.

## Wii Real mode in Dolphin

Wii Real creates a virtual USB Wii Remote for each connected player (right Joy-Con = Wii Remote, left Joy-Con = Nunchuk). Dolphin sees it as a real Wii Remote, the same way it sees Wii Remotes on a DolphinBar, and the game talks to it directly. Nothing in Dolphin needs mapping.

1. In this app, click **Wii Real**. It needs the WinUHid driver; if you've used Xbox mode, it's already installed.
2. In Dolphin, click **Controllers**. Set **Wii Remote 1** to **Real Wii Remote** (and 2-4 for more players). Under **Real Wii Remotes**, tick **Continuous Scanning**.
3. Start a game. Point with the right Joy-Con; press **R** to recenter the pointer.
4. For games that use only the Wii Remote, hold **SL + SR on the left Joy-Con** for 3 seconds to unplug the Nunchuk (two notes going down). Hold them again to plug it back in (two notes going up, then a snap). The player card shows "Nunchuk unplugged" while it's out, and it stays unplugged if the Joy-Cons reconnect.

Buttons are the same as Wii mode (A = A, B = ZR, 1/2 = Y/X, -/+/Home, D-pad = left Joy-Con arrows or right stick, Nunchuk C/Z = L/ZL). Tilt, swing and shake are your real Joy-Con motion, so shaking the Nunchuk works too.

**Wii MotionPlus** is built in, like on a Wii Remote Plus, and uses the right Joy-Con's gyro. Games that need it (Wii Sports Resort, Skyward Sword, Red Steel 2 and others) turn it on by themselves, and games that don't use it just see a normal Wii Remote. If the sword or aim slowly drifts, set the Joy-Con flat on a table and press **Calibrate Gyro**, then recenter in the game.

How the motion gets to the game (so it feels like a real Wii Remote Plus):
- The motion is the Joy-Con's raw gyro and accelerometer, read straight from each packet, before the app's PC gyro features (fusion, roll compensation, deadzone) change it. The Joy-Con's own timestamps put the samples back in even steps, removing Bluetooth jitter.
- The gyro uses Nintendo's real scale (the Cemuhook output is 12% lower on purpose, to look like a Switch 1 Joy-Con).
- Data reports go out 1000 times a second, each with the motion at that moment, averaged over one video frame. Dolphin keeps only the newest report at each of its bunched updates, so this way every update reads the current motion and nothing adds up wrong.
- For games that don't use the Nunchuk (like Swordplay), unplug it (left SL + SR): then every report carries MotionPlus data instead of every other one.
- `slim.log` shows the rates every 30 seconds, plus a "gyro scale check" (1.00 = the gyro and gravity agree).

Not supported yet: the Wii Remote speaker. The pointer assumes the sensor bar is **below** the TV (the Wii's default setting).

## Updating

Updates come from the main branch of https://github.com/GainzGoblin69/Switch2Connect-Slim. The `VERSION` file there holds the newest version number. The updater keeps `config.yaml` and the `.venv` folder. If a new version needs new libraries, it installs them before restarting. The .exe version updates too, as long as it stays in the `dist` folder where BUILD SLIM EXE.bat put it: it downloads the new version into this folder, rebuilds the .exe (a minute or two), swaps it in, and restarts. The .exe keeps its own settings in `dist\config.yaml`. The build log is saved as `exe_build.log` next to `slim.log`.

## Making an .exe (optional, later)

Once everything works from **RUN SLIM.bat**, double-click **BUILD SLIM EXE.bat** to make `dist\Switch2Connect_Slim.exe`. It runs without Python.

## What was changed from v3.5 (GPL-3.0 notice)

This is a modified version of Switch 2 Connect v3.5 by TommyWabg (https://github.com/TommyWabg/Switch2Connect), released under GPL-3.0 (see LICENSE.md). Changes:
- `src/slim.py` (new): the slim window.
- `src/romm_remote.py` (new): lets RomM TV choose the mode while it is open.
- `src/slim_updater.py` (new): in-app updates from this repo's main branch. When the .exe restarts itself, it starts the new .exe with a clean environment, so the new .exe doesn't look for Python in the old one's deleted unpack folder.
- `src/dolphin_wii.py` (new): Dolphin Wii Remote + Nunchuk profiles and DSU setup.
- `src/controller_art.py` (new): smooth Joy-Con 2 pictures drawn in each controller's own colors.
- `src/wiimote_device.py`, `src/wiimote_crypto_tables.py` (new): the Wii Remote and Nunchuk as seen by a Wii game, ported from Dolphin's emulated Wii Remote, including its MotionPlus (GPL-2.0-or-later).
- `src/wiimote_input.py` (new): Joy-Con input to Wii Remote input, including a port of Dolphin's IMU pointer and IR camera projection.
- `src/virtual_wiimote.py` (new): the virtual USB Wii Remote (WinUHid, 057E:0306) for Wii Real mode.
- `src/motion_timeline.py` (new): raw Joy-Con motion history on the Joy-Con's own clock, for Wii Real mode.
- `src/slim.py` also re-attaches `slim.log` after `controller.py` replaces the log handlers, so the windowless .exe keeps a full log. The .exe build leaves out comtypes' test suite.
- `src/controller.py`: motion counts as activity (for the idle turn-off), an optional hook that receives each packet's raw IMU sample before gyro processing, an optional up/down scale for the Joy-Con mouse sensor, an optional scroll-only stick on the Joy-Con moving the mouse, an optional speed multiplier for the mouse sensor, and an optional wait before the gyro takes over the mouse after the Joy-Con is lifted.
- `src/cemuhook_udp.py`, `src/virtual_controller.py`: motion for Dolphin is sent on each player's slot (player 1 = DSU pad 0), so the Dolphin profiles always match. It reuses the original engine and hides the original window.
- `src/discoverer.py`: adds a chip-only option. When the chip isn't available, it waits and looks for the chip again instead of using the PC's Bluetooth.
- `src/discoverer.py`, `src/controller.py`: PyBluez is now optional, because only the PC-Bluetooth route uses it.
- New files: `requirements-slim.txt`, `SETUP SLIM.bat`, `RUN SLIM.bat`, `BUILD SLIM EXE.bat` and this README.
