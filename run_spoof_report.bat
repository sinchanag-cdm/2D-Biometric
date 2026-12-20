@echo off
rem Double-click this file to turn data\liveness_log.txt into tables and a chart for the report.
cd /d "%~dp0"
call venv\Scripts\activate.bat
python -m eval.run_spoof_trials
if exist eval\results\liveness_trials.png start "" eval\results\liveness_trials.png
echo.
pause
