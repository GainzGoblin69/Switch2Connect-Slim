# Switch 2 Connect Slim

A stripped-down window for Switch 2 Connect v3.5. It's for playing with the ESP32-S3 chip only.

It has:
- **Chip status.** Controllers connect only through the chip. The PC's own Bluetooth is never used, even if it's on.
- **Connected controllers**, each with a Disconnect button.
- **Mode:** Switch 1, Switch 2, PS5, Xbox, or Mouse.
  - Switch 1, Switch 2 and PS5 use the USBIP driver.
  - Xbox switches to the WinUHid driver automatically. If WinUHid isn't installed, the app offers to install it.
  - Mouse turns the gyro into a mouse: ZR is left click, ZL is right click, and the right stick also moves the mouse. The other buttons keep working as the controller type you were using. Click another mode to leave Mouse mode.
- **Calibrate Gyro.** Put the controllers down on a flat surface, click the button, and don't touch them for about 8 seconds.
- **Chip Firmware...** opens the original firmware install and repair window.
- **Start with Windows** and **Open Log**.

The app always opens in your last game mode, never in Mouse mode.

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

## Making an .exe (optional, later)

Once everything works from **RUN SLIM.bat**, double-click **BUILD SLIM EXE.bat** to make `dist\Switch2Connect_Slim.exe`. It runs without Python.

## What was changed from v3.5 (GPL-3.0 notice)

This is a modified version of Switch 2 Connect v3.5 by TommyWabg (https://github.com/TommyWabg/Switch2Connect), released under GPL-3.0 (see LICENSE.md). Changes:
- `src/slim.py` (new): the slim window. It reuses the original engine and hides the original window.
- `src/discoverer.py`: adds a chip-only option. When the chip isn't available, it waits and looks for the chip again instead of using the PC's Bluetooth.
- `src/discoverer.py`, `src/controller.py`: PyBluez is now optional, because only the PC-Bluetooth route uses it.
- New files: `requirements-slim.txt`, `SETUP SLIM.bat`, `RUN SLIM.bat`, `BUILD SLIM EXE.bat` and this README.
