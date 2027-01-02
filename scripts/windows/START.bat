@echo off
cd /d "%~dp0"
if not exist "setup\install.ps1" (
  echo Extract the whole .zip file before installing:
  echo right-click the .zip, "Extract All...", and open START.bat in the extracted folder.
  pause
  exit /b 1
)
start "" powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -STA -WindowStyle Hidden -File "setup\install.ps1"
