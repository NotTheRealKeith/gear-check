@echo off
cd /d "%~dp0"
echo Installing what Gear Check needs...
py -3 -m pip install -r requirements.txt || python -m pip install -r requirements.txt
echo.
echo Done. Now double-click start_gearcheck.bat
pause
