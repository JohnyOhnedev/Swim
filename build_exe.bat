@echo off
REM Build the standalone SwimMeetPro.exe (single file, Windows).
REM Output: dist\SwimMeetPro.exe — copy it anywhere and double-click.
python -m pip install -r requirements.txt pyinstaller
python -m PyInstaller --noconfirm --clean --onefile --windowed --name SwimMeetPro --add-data "ui;ui" --add-data "participants_template.csv;." swim_timer_app.py
echo.
echo Built: dist\SwimMeetPro.exe
pause
