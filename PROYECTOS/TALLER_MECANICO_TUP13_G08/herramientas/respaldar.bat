@echo off
rem Hace un respaldo del sistema. Se puede ejecutar con doble clic o programarlo (ver programar_respaldo_windows.ps1).
rem Ubicación esperada: carpeta "herramientas" dentro del proyecto, con el entorno virtual "venv" en la carpeta del proyecto.
cd /d "%~dp0.."
if exist "venv\Scripts\python.exe" (
  "venv\Scripts\python.exe" manage.py respaldar
) else (
  python manage.py respaldar
)
if errorlevel 1 (
  echo.
  echo NO se pudo hacer el respaldo. Mira el mensaje de arriba.
  pause
  exit /b 1
)
if "%1"=="" pause
