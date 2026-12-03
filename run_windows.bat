@echo off
setlocal
cd /d "%~dp0"

echo.
 echo ========================================
 echo       SAMAHI EDUCATIONAL BLOG
 echo ========================================
echo.

where py >nul 2>nul
if errorlevel 1 goto NO_PY

py -3 --version >nul 2>nul
if errorlevel 1 goto NO_PY3

if not exist ".venv\Scripts\python.exe" (
    echo [1/3] Creating Python virtual environment...
    py -3 -m venv .venv
    if errorlevel 1 goto VENV_ERROR
)

if not exist ".venv\Scripts\python.exe" goto VENV_MISSING

echo [2/3] Installing requirements...
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 goto PIP_ERROR

echo [3/3] Starting blog server...
echo Open http://127.0.0.1:5000 in your browser.
echo Press Ctrl+C to stop the server.
".venv\Scripts\python.exe" app.py
goto END

:NO_PY
echo ERROR: Python Launcher "py" was not found. Install Python and enable the Python Launcher.
goto END

:NO_PY3
echo ERROR: Python 3 was not found. Check your Python installation.
goto END

:VENV_ERROR
echo ERROR: Could not create the virtual environment.
goto END

:VENV_MISSING
echo ERROR: The virtual environment Python executable is missing.
goto END

:PIP_ERROR
echo ERROR: Could not install requirements. Check your internet connection.
goto END

:END
echo.
pause
endlocal
