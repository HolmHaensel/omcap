@echo off
rem Double-click (after E-M1 Capture runs) to send its live view to the "DirectShow Softcam" webcam.
rem One-time setup: docs\setup.md, "Use as webcam (Windows)".
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" (set PY=.venv\Scripts\python.exe) else (set PY=python)
%PY% -B -m omcap.webcam_win %*
if errorlevel 1 (
  echo.
  echo The webcam could not start ^(see above^). Setup: docs\setup.md
  pause
)
