@echo off
rem Double-click this file to try the liveness check. Every attempt is saved in data\liveness_log.txt
cd /d "%~dp0"
call venv\Scripts\activate.bat

:again
echo.
choice /c RPV /m "This attempt is: REAL face (R), PHOTO attack (P) or VIDEO replay attack (V)"
if errorlevel 3 (set LABEL=video) else if errorlevel 2 (set LABEL=photo) else (set LABEL=real)
echo A camera window will open. Look straight, then follow the text and the arrow.
python -m liveness.challenges %LABEL%
echo.
choice /c YN /m "Try again"
if errorlevel 2 goto end
goto again

:end
