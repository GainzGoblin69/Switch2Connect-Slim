@echo off
REM One-time setup for Switch 2 Connect Slim: makes a private Python environment
REM in the .venv folder and installs the libraries the app needs.
setlocal
cd /d "%~dp0"

py -3.12 --version >nul 2>nul
if errorlevel 1 (
    echo Python 3.12 was not found.
    echo Install Python 3.12 from https://www.python.org/downloads/ and run this again.
    echo ^(Newer Python versions will not work with this app's libraries.^)
    pause
    exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
    echo Creating the Python environment...
    py -3.12 -m venv .venv
    if errorlevel 1 (
        echo Could not create the environment.
        pause
        exit /b 1
    )
)

echo Installing libraries. This takes a few minutes the first time...
".venv\Scripts\python.exe" -m pip install --upgrade pip
".venv\Scripts\python.exe" -m pip install -r requirements-slim.txt
if errorlevel 1 (
    echo.
    echo Library install failed. Copy the messages above and send them over.
    pause
    exit /b 1
)

echo.
echo Setup finished. Start the app with "RUN SLIM.bat".
pause
