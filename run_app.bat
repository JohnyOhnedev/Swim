@echo off
cd /d "%~dp0"

if exist "%LOCALAPPDATA%\Programs\Python\Python313\python.exe" (
    "%LOCALAPPDATA%\Programs\Python\Python313\python.exe" swim_timer_app.py
    goto :done
)

where py >nul 2>nul
if %errorlevel%==0 (
    py swim_timer_app.py
    goto :done
)

python swim_timer_app.py

:done
if errorlevel 1 (
    echo.
    echo Python was not found or failed to launch.
    pause
)
