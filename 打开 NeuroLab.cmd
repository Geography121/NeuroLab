@echo off
cd /d "%~dp0"
title NeuroLab
".venv\Scripts\python.exe" -B web\launch.py
if errorlevel 1 pause
