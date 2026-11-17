@echo off
rem  run_app.bat - the live dashboard (rule-based vs CNN vs Mamba on the Styx).  Options: --theme light, --tag fault
cd /d "%~dp0"
python -m fmapp %*
if errorlevel 1 pause
