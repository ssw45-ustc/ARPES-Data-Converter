@echo off
setlocal
pushd "%~dp0"
python -X utf8 -m arpes
if errorlevel 1 pause
popd
