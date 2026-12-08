@echo off
setlocal
set "APP=%~dp0gui_launcher.py"

if not exist "%APP%" (
    echo [Video Scanner] gui_launcher.py was not found next to this script.
    pause
    exit /b 1
)

rem Prefer the Windows virtual environment created for this project.
if exist "%~dp0.venv-win\Scripts\pythonw.exe" (
    start "" "%~dp0.venv-win\Scripts\pythonw.exe" "%APP%" %*
    exit /b 0
)

if exist "%~dp0.venv\Scripts\pythonw.exe" (
    start "" "%~dp0.venv\Scripts\pythonw.exe" "%APP%" %*
    exit /b 0
)

if exist "%~dp0.venv\Scripts\python.exe" (
    "%~dp0.venv\Scripts\python.exe" "%APP%" %*
    exit /b %errorlevel%
)

rem Fall back to the Python launcher / system Python.
where pyw >nul 2>nul
if not errorlevel 1 (
    start "" pyw -3 "%APP%" %*
    exit /b 0
)

where pythonw >nul 2>nul
if not errorlevel 1 (
    start "" pythonw "%APP%" %*
    exit /b 0
)

where py >nul 2>nul
if not errorlevel 1 (
    py -3 "%APP%" %*
    exit /b %errorlevel%
)

where python >nul 2>nul
if not errorlevel 1 (
    python "%APP%" %*
    exit /b %errorlevel%
)

echo.
echo [Video Scanner] Python 3 was not found.
echo Install Python 3.12+ or create the .venv-win environment first.
echo.
pause
exit /b 1
