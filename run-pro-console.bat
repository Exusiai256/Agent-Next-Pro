@echo off
setlocal
cd /d "%~dp0"


where python >nul 2>nul
if not errorlevel 1 goto have_python
where py >nul 2>nul
if not errorlevel 1 goto have_python
goto no_python

:have_python
if not exist ".venv\Scripts\pythonw.exe" goto no_env
start "" ".venv\Scripts\pythonw.exe" _boot\run.py --console
exit /b 0

:no_env
echo.
echo Pro dependencies are not installed yet.
echo Run AgentNextOOBE.exe (or oobe\oobe.py) once, then double-click this file again.
echo.
pause
exit /b 1

:no_python
echo.
echo Python was not found.
echo Install Python 3.10 or newer from the official page, then run AgentNextOOBE.exe (or oobe\oobe.py).
echo.
start "" "https://www.python.org/downloads/windows/"
echo Opening the Python download page...
pause
exit /b 1
