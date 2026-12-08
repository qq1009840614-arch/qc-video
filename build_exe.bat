@echo off
setlocal
cd /d "%~dp0"

set "PY=%~dp0.venv-win\Scripts\python.exe"
if not exist "%PY%" (
    echo [Build] .venv-win\Scripts\python.exe was not found.
    echo [Build] Create the Windows environment and install requirements first.
    exit /b 1
)

"%PY%" -c "import PyInstaller" >nul 2>nul
if errorlevel 1 (
    echo [Build] Installing PyInstaller...
    "%PY%" -m pip install pyinstaller==6.11.1 pyinstaller-hooks-contrib==2024.11
    if errorlevel 1 exit /b 1
)

echo [Build] Building dist\VideoScanner.exe ...

"%PY%" -m PyInstaller ^
    --noconfirm --clean --onefile --windowed ^
    --name VideoScanner ^
    --icon "icon.ico" ^
    --add-data "icon.ico;." ^
    --add-data "docs\logo.png;docs" ^
    --hidden-import gui ^
    --hidden-import video_analyzer ^
    --hidden-import torch.cuda ^
    --hidden-import torch.nn ^
    --hidden-import torch.nn.functional ^
    --hidden-import torch.amp ^
    --hidden-import torch.backends.cudnn ^
    --hidden-import PIL.Image ^
    --hidden-import PIL.ImageDraw ^
    --hidden-import imageio_ffmpeg ^
    --hidden-import customtkinter ^
    --collect-data customtkinter ^
    --copy-metadata imageio ^
    --copy-metadata imageio-ffmpeg ^
    --copy-metadata moviepy ^
    --collect-binaries torch ^
    --collect-submodules moviepy ^
    --collect-submodules imageio ^
    --collect-all imageio_ffmpeg ^
    --exclude-module matplotlib ^
    --exclude-module pandas ^
    --exclude-module scipy ^
    --distpath dist ^
    --workpath build ^
    gui_launcher.py

if errorlevel 1 (
    echo [Build] FAILED
    exit /b 1
)

echo [Build] Done: dist\VideoScanner.exe
dir dist\VideoScanner.exe
exit /b 0
