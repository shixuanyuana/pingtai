@echo off
cd /d "%~dp0"
echo This creates a release commit in shixuanyuana/megashot-ci-demo.
choice /m "Publish a simulated release"
if errorlevel 2 exit /b
python source.py publish
if errorlevel 1 goto failed
echo Watch http://127.0.0.1:18080/job/megashot-smoke/
goto done
:failed
echo Check GitHub connection and repository history before retrying.
:done
pause
