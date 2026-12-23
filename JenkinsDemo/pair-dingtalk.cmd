@echo off
cd /d "%~dp0.."
python -m app.dingtalk_pair
if errorlevel 1 pause
