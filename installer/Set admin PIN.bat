@echo off
title Set the FaceVault admin PIN
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0setup\set_admin_pin.ps1"
pause
