@echo off
setlocal
cd /d "%~dp0"
where py >nul 2>nul
if errorlevel 1 goto python
py -3 launch.py %*
goto finished
:python
where python >nul 2>nul
if errorlevel 1 goto missing
python launch.py %*
:finished
if errorlevel 1 pause
exit /b
:missing
echo Install Python 3.12 from python.org, enable Add Python to PATH, then run again.
pause
exit /b 1
