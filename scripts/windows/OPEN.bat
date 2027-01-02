@echo off
cd /d "%~dp0"
rem the studio opens without a console window; closing its window ends everything
start "" "venv\Scripts\pythonw.exe" -m tonefx_studio.launcher %*
