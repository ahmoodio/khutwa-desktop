@echo off
setlocal
cd /d "%~dp0"
title Build Khutwa for Windows

echo Building Khutwa.exe and its portable Windows folder.
echo First build needs internet and Python 3.10 or newer.
echo.

if exist ".build-venv\Scripts\python.exe" goto dependencies
where py >nul 2>nul
if errorlevel 1 goto python
py -3 -m venv .build-venv
if errorlevel 1 goto failed
goto dependencies

:python
where python >nul 2>nul
if errorlevel 1 goto missing
python -m venv .build-venv
if errorlevel 1 goto failed

:dependencies
".build-venv\Scripts\python.exe" -m pip install -r requirements-build.txt
if errorlevel 1 goto failed
".build-venv\Scripts\python.exe" -m unittest discover -s tests -p test_desktop_service.py
if errorlevel 1 goto failed
".build-venv\Scripts\python.exe" -m unittest discover -s tests -p test_daily_planner.py
if errorlevel 1 goto failed
".build-venv\Scripts\python.exe" desktop_app.py --check
if errorlevel 1 goto failed
".build-venv\Scripts\python.exe" build_native.py
if errorlevel 1 goto failed

echo.
echo Done: release\Khutwa-Windows\Khutwa.exe
echo Send release\Khutwa-Windows.zip to your friend.
echo Keep the whole extracted folder together, including _internal and data.
echo Your friend will not need Python installed.
explorer "release\Khutwa-Windows"
pause
exit /b 0

:missing
echo Install Python 3.12 from https://www.python.org/downloads/windows/
echo Enable Add Python to PATH, then run this builder again.
pause
exit /b 1

:failed
echo.
echo Build failed. The error is shown above. No successful EXE build is claimed.
pause
exit /b 1
