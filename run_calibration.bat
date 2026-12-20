@echo off
rem Double-click this file to record your liveness numbers.
cd /d "%~dp0"

if not exist venv\Scripts\python.exe (
    echo Creating the virtual environment...
    py -3.11 -m venv venv
)
call venv\Scripts\activate.bat

echo Checking libraries (the first time this can take a few minutes)...
python -m pip install -q -r requirements-liveness.txt
python scripts\download_models.py

echo.
echo A camera window will open. Follow the yellow and green text on it.
echo.
python -m liveness.calibrate

echo.
pause
