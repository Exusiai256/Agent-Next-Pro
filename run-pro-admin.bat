@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"
title Agent Next Pro (Administrator)

rem ------------------------------------------------------------------
rem  run-pro-admin.bat —— 以管理员身份打开 Agent Next Pro
rem  HARNESS 里涉及管理员权限的操作（改系统服务/注册表/账户、写系统目录等）
rem  在普通权限下会被拦下，并提示：
rem    该功能需要管理员权限，请使用管理员权限打开.bat文件
rem  这个 bat 就是干这个的：不是管理员就自动请求提权，已经是管理员就直接启动。
rem ------------------------------------------------------------------

fltmc >nul 2>&1
if not errorlevel 1 goto :elevated

echo 正在请求管理员权限，请在弹窗里点「是」…
powershell -NoProfile -ExecutionPolicy Bypass -Command "try { Start-Process -FilePath '%~f0' -Verb RunAs -ErrorAction Stop } catch { exit 1 }"
if errorlevel 1 goto :denied
exit /b 0

:denied
echo.
echo 没有拿到管理员权限。该功能需要管理员权限，请使用管理员权限打开.bat文件
echo （也可以右键本文件，选「以管理员身份运行」。）
echo.
pause
exit /b 1

:elevated
echo 已以管理员身份运行 Agent Next Pro。HARNESS 的管理员操作现在可以执行了。
if exist "AgentNextPro.exe" goto :run_exe
if exist ".venv\Scripts\pythonw.exe" if exist "_boot\run.py" goto :run_source

echo.
echo 没有找到 AgentNextPro.exe，也没有找到 .venv 和 _boot\run.py。
echo 请确认这个 bat 放在 Agent Next Pro 的程序目录里（和 AgentNextPro.exe 或 run-pro.bat 在一起）。
echo.
pause
exit /b 1

:run_exe
start "" "AgentNextPro.exe"
exit /b 0

:run_source
start "" ".venv\Scripts\pythonw.exe" _boot\run.py
exit /b 0
