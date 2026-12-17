@echo off
setlocal
pushd "%~dp0" || exit /b 1
py -3 -I -c "import sys, tkinter; sys.exit(sys.version_info < (3, 10))" >nul 2>&1
if not errorlevel 1 goto launcher
python -I -c "import sys, tkinter; sys.exit(sys.version_info < (3, 10))" >nul 2>&1
if not errorlevel 1 goto python
echo Install Python 3.10+ with Tcl/Tk from https://www.python.org/downloads/windows/
echo Then run this file again.
goto failed

:launcher
py -3 -I -X utf8 start.py %*
goto finish
:python
python -I -X utf8 start.py %*
:finish
if errorlevel 1 goto failed
popd
exit /b 0

:failed
popd
pause
exit /b 1
