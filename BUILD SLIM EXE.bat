@echo off
REM Optional: builds a single Switch2Connect_Slim.exe in the dist folder, so the app
REM runs without Python. Run "SETUP SLIM.bat" first. Only worth doing once the slim
REM app works well when started with "RUN SLIM.bat".
REM The app's updater runs this with SLIM_NO_PAUSE=1 (no "press a key" stops) and
REM SLIM_DIST set to a staging folder, because the running .exe in dist is locked.
setlocal
cd /d "%~dp0"
if not defined SLIM_DIST set "SLIM_DIST=dist"
if not exist ".venv\Scripts\python.exe" (
    echo Run "SETUP SLIM.bat" first.
    if not defined SLIM_NO_PAUSE pause
    exit /b 1
)
".venv\Scripts\python.exe" -m pip install pyinstaller==6.20.0
if errorlevel 1 (
    if not defined SLIM_NO_PAUSE pause
    exit /b 1
)

for /d /r src %%p in (__pycache__) do if exist "%%p\" rmdir /S /Q "%%p"

".venv\Scripts\python.exe" -m PyInstaller --noconsole --onefile --clean --noconfirm --paths src --distpath "%SLIM_DIST%" ^
 --add-binary "drivers/WinUHid.dll;drivers" --add-binary "drivers/WinUHidDevs.dll;drivers" ^
 --add-binary "drivers/dualsense_haptic_native.dll;drivers" ^
 --add-data "resources;resources" --add-data "config.yaml;resources" ^
 --add-data "drivers/install_driver.ps1;drivers" --add-data "drivers/install.bat;drivers" ^
 --add-data "drivers/uninstall_driver.ps1;drivers" --add-data "drivers/uninstall.bat;drivers" ^
 --add-data "drivers/uninstall_vigembus.ps1;drivers" --add-data "drivers/uninstall_vigembus.bat;drivers" ^
 --add-data "drivers/install_usbip.ps1;drivers" ^
 --add-data "drivers/uninstall_usbip.ps1;drivers" --add-data "drivers/WinUHidDriver.inf;drivers" ^
 --add-data "drivers/WinUHidDriver.dll;drivers" --add-data "drivers/winuhiddriver.cat;drivers" ^
 --add-data "drivers/WinUHidDriver.cer;drivers" --add-data "drivers/esp32s3;drivers/esp32s3" ^
 --add-data "drivers/hidhide;drivers/hidhide" --add-data "firmware_bin;firmware_bin" ^
 --add-data "src;src" ^
 --collect-all vgamepad --collect-all imufusion --collect-all bleak --collect-all winrt ^
 --collect-all hid --collect-all libusb_package --collect-all comtypes ^
 --hidden-import imufusion --hidden-import hid --hidden-import usb.core --hidden-import usb.util ^
 --hidden-import libusb_package --hidden-import driver_install_helper --hidden-import usb_hid_controller ^
 --hidden-import hidhide --hidden-import usbip_server --hidden-import usbip_dualsense_server ^
 --hidden-import dualsense_descriptors --hidden-import dualsense_structs --hidden-import dualsense_haptic ^
 --hidden-import dualsense_server_process --hidden-import audio_endpoint_guard ^
 --hidden-import comtypes --hidden-import comtypes.client --hidden-import comtypes.automation ^
 --exclude-module comtypes.test ^
 --name "Switch2Connect_Slim" --icon="resources/images/icon.ico" src/slim.py
set "BUILD_EXIT=%ERRORLEVEL%"
echo.
if "%BUILD_EXIT%"=="0" echo Done: %SLIM_DIST%\Switch2Connect_Slim.exe
if not defined SLIM_NO_PAUSE pause
exit /b %BUILD_EXIT%
