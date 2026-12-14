@echo off
rem Makes a "Gear Check" shortcut with the Gear Check logo on your desktop and in the Start menu.
rem It starts Gear Check without a console window (the same as start_gearcheck.bat).
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "$here = (Get-Location).Path;" ^
  "$py = (Get-Command pyw -ErrorAction SilentlyContinue).Source; $arg = '-3 \"' + $here + '\gearcheck.py\"';" ^
  "if (-not $py) { $py = (Get-Command pythonw -ErrorAction SilentlyContinue).Source; $arg = '\"' + $here + '\gearcheck.py\"' }" ^
  "if (-not $py) { Write-Host 'Python was not found. Install Python 3 first.'; exit 1 }" ^
  "$shell = New-Object -ComObject WScript.Shell;" ^
  "foreach ($dir in @([Environment]::GetFolderPath('Desktop'), [Environment]::GetFolderPath('Programs'))) {" ^
  "  $lnk = $shell.CreateShortcut((Join-Path $dir 'Gear Check.lnk'));" ^
  "  $lnk.TargetPath = $py; $lnk.Arguments = $arg; $lnk.WorkingDirectory = $here;" ^
  "  $lnk.IconLocation = (Join-Path $here 'assets\gearcheck.ico') + ',0';" ^
  "  $lnk.Description = 'Gear Check for Path of Exile 2'; $lnk.Save() }" ^
  "Write-Host 'Made a Gear Check shortcut on your desktop and in the Start menu.'"
