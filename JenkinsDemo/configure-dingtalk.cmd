@echo off
cd /d "%~dp0.."
python -m app.dingtalk
if errorlevel 1 pause
