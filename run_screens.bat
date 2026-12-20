@echo off
rem Double-click this file to open the enrol and unlock screens.
cd /d "%~dp0"
call venv\Scripts\activate.bat
python -m pip install -q customtkinter
python -m ui.liveness_demo
if errorlevel 1 pause
