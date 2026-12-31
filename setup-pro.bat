@echo off
setlocal
cd /d "%~dp0"


where python >nul 2>nul
if not errorlevel 1 goto have_python
where py >nul 2>nul
if not errorlevel 1 goto have_python
goto no_python

:have_python
if not exist ".venv\Scripts\python.exe" (
    python -m venv .venv
    if errorlevel 1 goto failed
)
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
