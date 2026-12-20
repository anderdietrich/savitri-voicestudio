@echo off
rem Gera o instalador instalador\saida\SavitriVoiceStudio-Setup-<versao>.exe
rem Precisa do Inno Setup 6:  winget install JRSoftware.InnoSetup
set ISCC=%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe
if not exist "%ISCC%" set ISCC=%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe
if not exist "%ISCC%" (
  echo Nao encontrei o Inno Setup 6. Instale com:  winget install JRSoftware.InnoSetup
  pause
  exit /b 1
)
"%ISCC%" "%~dp0savitri.iss"
pause
