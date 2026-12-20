@echo off
rem Abre o instalador grafico (baixa os motores de voz e cria os atalhos).
start "" powershell -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File "%~dp0instalador\configurar.ps1"
