@echo off
setlocal
python -c "import tkinter" >nul 2>&1
if errorlevel 1 goto py
python "%~dp0msp430_scope.py"
if errorlevel 1 pause
goto :eof
:py
py -3 -c "import tkinter" >nul 2>&1
if errorlevel 1 goto missing
py -3 "%~dp0msp430_scope.py"
if errorlevel 1 pause
goto :eof
:missing
echo Python 3 with Tkinter is required.
pause
