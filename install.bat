@echo off
cd /d "%~dp0"
echo Installing what Gear Check needs...
py -3 -m pip install -r requirements.txt || python -m pip install -r requirements.txt
echo.
call create_shortcut.bat
echo.
echo Done. Start Gear Check from the shortcut on your desktop (or start_gearcheck.bat).
pause
