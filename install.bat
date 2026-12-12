@echo off
cd /d "%~dp0"
echo Installing what Gear Check needs...
py -3 -m pip install -r requirements.txt || python -m pip install -r requirements.txt
if not exist config.ini copy config.example.ini config.ini >nul
echo.
echo Done. Now double-click start_gearcheck.bat
pause
