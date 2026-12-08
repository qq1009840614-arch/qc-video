"""Fatal-error-safe launcher for the Video Scanner GUI.

The one-click scripts start this module instead of gui.py so that startup
failures are reported in a message box and a log file, even when Python runs
with no console window (pythonw.exe / windowed builds).
"""

import ctypes
import multiprocessing
import os
import sys
import tempfile
import traceback
from pathlib import Path


def _app_base_dir():
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


BASE_DIR = _app_base_dir()


def _error_log_path():
    return BASE_DIR / "gui_launcher_error.log"


def _show_error(message, details):
    log_path = _error_log_path()
    try:
        log_path.write_text(details, encoding="utf-8")
    except OSError:
        try:
            log_path = Path(tempfile.gettempdir()) / "video_scanner_error.log"
            log_path.write_text(details, encoding="utf-8")
        except OSError:
            pass

    text = f"{message}\n\n详细信息: {log_path}"
    if sys.platform == "win32":
        try:
            ctypes.windll.user32.MessageBoxW(0, text, "Video Scanner", 0x10)
            return
        except Exception:
            pass

    try:
        import tkinter as tk
        from tkinter import messagebox

        root = tk.Tk()
        root.withdraw()
        messagebox.showerror("Video Scanner", text)
        root.destroy()
    except Exception:
        try:
            print(text, file=sys.stderr)
        except Exception:
            pass


def main():
    video_path = None
    if len(sys.argv) > 1:
        candidate = Path(sys.argv[1]).expanduser()
        if not candidate.is_absolute():
            candidate = Path.cwd() / candidate
        video_path = str(candidate)

    os.chdir(BASE_DIR)
    sys.path.insert(0, str(BASE_DIR))

    try:
        import gui

        gui.launch_gui(video_path)
    except Exception:
        _show_error(
            "无法启动 Video Scanner。\n\n"
            "请确认已安装依赖（pip install -r requirements.txt），"
            "并且 Python 环境完整。",
            traceback.format_exc(),
        )
        return 1
    return 0


if __name__ == "__main__":
    multiprocessing.freeze_support()
    sys.exit(main())
