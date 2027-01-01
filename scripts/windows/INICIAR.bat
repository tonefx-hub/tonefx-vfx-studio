@echo off
cd /d "%~dp0"
rem o estudio abre sem janela preta; fechar a janela dele encerra tudo
start "" "venv\Scripts\pythonw.exe" -m tonefx_studio.launcher %*
