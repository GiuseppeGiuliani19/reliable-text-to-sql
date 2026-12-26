@echo off
title Reliable Text-to-SQL
cd /d "%~dp0"
set PYTHONUTF8=1
if not exist ".venv\Scripts\python.exe" (
  echo Manca l'ambiente Python: segui le istruzioni del README.
  pause
  exit /b 1
)
echo Tra qualche secondo l'app si apre nel browser.
echo Per chiudere l'app chiudi questa finestra.
echo.
".venv\Scripts\python.exe" -m reliable_sql.server --open
pause
