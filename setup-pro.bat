@echo off
setlocal
cd /d "%~dp0"

rem Prefer the Python launcher (py -3), then python on PATH.
rem Remember which one actually exists; never hard-code "python".
set "PY_CMD="
where py >nul 2>nul
if not errorlevel 1 set "PY_CMD=py -3"
if not defined PY_CMD (
    where python >nul 2>nul
    if not errorlevel 1 set "PY_CMD=python"
)
if not defined PY_CMD goto no_python

if exist ".venv\Scripts\python.exe" goto install
%PY_CMD% -m venv .venv
if errorlevel 1 (
    echo.
    echo Failed to create the virtual environment with: %PY_CMD%
    echo Make sure Python 3.10 or newer is installed and try again.
    goto failed
)

:install
".venv\Scripts\python.exe" -m pip install --upgrade pip
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 goto failed
echo.
echo Pro dependencies installed.
pause
exit /b 0

:no_python
echo.
echo Python was not found.
echo Install Python 3.10 or newer from the official page first.
echo During setup, enable "Add python.exe to PATH".
echo.
start "" "https://www.python.org/downloads/windows/"
echo Opening the Python download page...
pause
exit /b 1

:failed
echo.
echo Installation failed. Check the network and try again.
pause
exit /b 1
