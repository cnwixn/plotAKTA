@echo off
rem Windows one-click start: double-click this file.
setlocal
cd /d "%~dp0"

where py >nul 2>nul
if %errorlevel%==0 (
    py -3 launch.py %*
    goto finish
)
where python >nul 2>nul
if %errorlevel%==0 (
    python launch.py %*
    goto finish
)

echo Python 3 was not found.
echo Install it from https://www.python.org/downloads/ and double-click start.bat again.
pause
exit /b 1

:finish
if errorlevel 1 pause
