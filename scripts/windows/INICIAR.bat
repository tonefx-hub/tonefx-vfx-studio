@echo off
cd /d "%~dp0"
title ToneFX VFX Studio
rem fechar a janela do estudio encerra esta tambem
venv\Scripts\python.exe -m tonefx_studio --window --no-sdk-update %* || pause
