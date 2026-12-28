@echo off
REM Starts Switch 2 Connect Slim. The black console window shows the app's log;
REM if something goes wrong, copy what it says and send it over.
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    echo Run "SETUP SLIM.bat" first.
    pause
    exit /b 1
)
".venv\Scripts\python.exe" src\slim.py
if errorlevel 1 pause
