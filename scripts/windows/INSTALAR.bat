@echo off
cd /d "%~dp0"
if not exist "instalador\instalar.ps1" (
  echo Extraia o arquivo .zip inteiro antes de instalar:
  echo botao direito no .zip, "Extrair Tudo...", e abra INSTALAR.bat na pasta extraida.
  pause
  exit /b 1
)
start "" powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -STA -WindowStyle Hidden -File "instalador\instalar.ps1"
