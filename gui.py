"""Modern CustomTkinter desktop UI for Video Scanner.

Run with:
    python gui.py [video_file]

Analysis runs on a background thread; the UI polls a queue for progress,
log output and results.
"""

import io
import os
import queue
import sys
import threading
import time
import traceback
from contextlib import redirect_stderr, redirect_stdout
from datetime import timedelta
from pathlib import Path

import customtkinter as ctk
import tkinter as tk
from tkinter import filedialog, font as tkfont, messagebox, ttk


APP_TITLE = "Video Scanner - 视频质量分析"
BASE_DIR = Path(__file__).resolve().parent

# CustomTkinter accepts (light, dark) tuples and switches them automatically.
BG = ("#eef2f9", "#0b1220")
CARD = ("#ffffff", "#111a2e")
CARD2 = ("#f8fafc", "#0f172a")
INPUT_BG = ("#f8fafc", "#0b1220")
TEXT = ("#0f172a", "#e6edf7")
MUTED = ("#64748b", "#94a3b8")
BORDER = ("#e2e8f0", "#1e293b")
SIDEBAR = ("#0f172a", "#070d18")
HEADER = SIDEBAR
PRIMARY = ("#2563eb", "#3b82f6")
PRIMARY_HOVER = ("#1d4ed8", "#2563eb")
RED = ("#dc2626", "#f87171")
ORANGE = ("#ea580c", "#fb923c")
PURPLE = ("#7c3aed", "#a78bfa")
BLUE = ("#0284c7", "#38bdf8")
GREEN = ("#16a34a", "#4ade80")

LIGHT = {
    "bg": "#eef2f9",
    "card": "#ffffff",
    "card2": "#f8fafc",
    "text": "#0f172a",
    "muted": "#64748b",
    "border": "#e2e8f0",
    "grid": "#e2e8f0",
    "row_alt": "#f8fafc",
    "selection": "#dbeafe",
    "drop": "#dc2626",
    "stutter": "#ea580c",
    "fps": "#7c3aed",
    "audio": "#0284c7",
    "green": "#16a34a",
    "heading": "#eef2f9",
}

DARK = {
    "bg": "#0b1220",
    "card": "#111a2e",
    "card2": "#0f172a",
    "text": "#e6edf7",
    "muted": "#94a3b8",
    "border": "#1e293b",
    "grid": "#1e293b",
    "row_alt": "#0f172a",
    "selection": "#1e3a8a",
    "drop": "#f87171",
    "stutter": "#fb923c",
    "fps": "#a78bfa",
    "audio": "#38bdf8",
    "green": "#4ade80",
    "heading": "#17243d",
}

VIDEO_EXTENSIONS = {".mp4", ".avi", ".mov", ".mkv"}

STAGE_INFO = {
    "dropped_frames": ("正在分析丢帧", 0, 35),
    "stuttering": ("正在分析卡顿", 35, 20),
    "fps_drops": ("正在分析 FPS 波动", 55, 20),
    "audio": ("正在分析音频", 75, 25),
}

NAV_ITEMS = (
    ("overview", "概览"),
    ("dropped", "丢帧"),
    ("stutter", "卡顿"),
    ("fps", "FPS 下降"),
    ("audio", "音频"),
    ("log", "运行日志"),
)


class _Cancelled(Exception):
    """Signals a user cancellation request from the worker thread."""


class _QueueWriter(io.TextIOBase):
    """Redirects stdout/stderr writes into the UI message queue."""

    def __init__(self, message_queue):
        self.message_queue = message_queue

    def write(self, text):
        if text:
            self.message_queue.put({"kind": "log", "text": text})
        return len(text)

    def flush(self):
        pass


def _pick_font(root, candidates, fallback):
    families = set(tkfont.families(root))
    for family in candidates:
        if family in families:
            return family
    return fallback


def _format_seconds(seconds):
    try:
        seconds = max(0, int(seconds))
    except (TypeError, ValueError):
        return "0:00"
    hours, remainder = divmod(seconds, 3600)
    minutes, secs = divmod(remainder, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes}:{secs:02d}"


def _event_seconds(event):
    value = event.get("time_seconds")
    if isinstance(value, (int, float)):
        return float(value)

    timestamp = event.get("timestamp")
    if isinstance(timestamp, (int, float)):
        return float(timestamp)
    if not isinstance(timestamp, str):
        return None

    text = timestamp.strip()
    if "," in text and "day" in text:
        text = text.split(",", 1)[1].strip()
    parts = text.split(":")
    try:
        numbers = [float(part) for part in parts]
    except ValueError:
        return None
    if len(numbers) == 3:
        return numbers[0] * 3600 + numbers[1] * 60 + numbers[2]
    if len(numbers) == 2:
        return numbers[0] * 60 + numbers[1]
    if len(numbers) == 1:
        return numbers[0]
    return None


class VideoScannerApp(ctk.CTk):
    def __init__(self):
        ctk.set_appearance_mode("dark")
        ctk.set_default_color_theme("blue")
        super().__init__()

        self.title(APP_TITLE)
        self.configure(fg_color=BG)
        self.minsize(1100, 760)
        self.geometry("1240x900")

        self.font_family = _pick_font(
            self,
            [
                "Microsoft YaHei UI",
                "Microsoft YaHei",
                "PingFang SC",
                "Noto Sans CJK SC",
                "Noto Sans SC",
                "WenQuanYi Micro Hei",
                "DejaVu Sans",
            ],
            "DejaVu Sans",
        )
        self.mono_family = _pick_font(
            self,
            ["Cascadia Mono", "Consolas", "DejaVu Sans Mono", "Courier New"],
            "DejaVu Sans Mono",
        )

        self.font_title = ctk.CTkFont(
            family=self.font_family, size=23, weight="bold"
        )
        self.font_subtitle = ctk.CTkFont(
            family=self.font_family, size=12
        )
        self.font_h2 = ctk.CTkFont(
            family=self.font_family, size=14, weight="bold"
        )
        self.font_body = ctk.CTkFont(
            family=self.font_family, size=12
        )
        self.font_small = ctk.CTkFont(
            family=self.font_family, size=11
        )
        self.font_tiny = ctk.CTkFont(
            family=self.font_family, size=10
        )
        self.font_value = ctk.CTkFont(
            family=self.font_family, size=13, weight="bold"
        )
        self.font_stat = ctk.CTkFont(
            family=self.font_family, size=30, weight="bold"
        )
        self.font_mono = ctk.CTkFont(
            family=self.mono_family, size=11
        )

        self.message_queue = queue.Queue()
        self.cancel_event = threading.Event()
        self.worker_thread = None
        self.running = False
        self.payload = None
        self.current_page = None

        self.path_var = tk.StringVar()
        self.status_var = tk.StringVar(value="就绪 · 请选择要分析的视频文件")
        self.progress_var = tk.StringVar(value="0%")
        self.cpu_var = tk.BooleanVar(value=False)
        self.debug_var = tk.BooleanVar(value=False)
        self.ignore_cache_var = tk.BooleanVar(value=False)
        self.sensitivity_var = tk.StringVar(value="1.0")
        self.dark_var = tk.BooleanVar(value=True)

        self.info_vars = {
            "resolution": tk.StringVar(value="–"),
            "codec": tk.StringVar(value="–"),
            "fps": tk.StringVar(value="–"),
            "duration": tk.StringVar(value="–"),
            "frames": tk.StringVar(value="–"),
            "size": tk.StringVar(value="–"),
        }
        self.count_vars = {
            "dropped": tk.StringVar(value="共 0 条事件"),
            "stutter": tk.StringVar(value="共 0 条事件"),
            "fps": tk.StringVar(value="共 0 条事件"),
            "audio": tk.StringVar(value="共 0 条事件"),
        }
        self.stat_vars = {
            "dropped": tk.StringVar(value="–"),
            "stutter": tk.StringVar(value="–"),
            "fps": tk.StringVar(value="–"),
            "audio": tk.StringVar(value="–"),
        }
        self.stat_labels = {}
        self.nav_buttons = {}
        self.pages = {}

        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=1)

        self._build_menu()
        self._build_header()
        self._build_body()
        self._set_icon()
        self._center_window()
        self._apply_theme()
        self._show_page("overview")
        self.after(80, self._poll_queue)

    # --------------------------------------------------------------- theme
    def _palette(self):
        return DARK if ctk.get_appearance_mode() == "Dark" else LIGHT

    def _toggle_theme(self):
        ctk.set_appearance_mode("dark" if self.dark_var.get() else "light")
        self._apply_theme()

    def _apply_theme(self):
        palette = self._palette()
        if hasattr(self, "timeline"):
            self.timeline.configure(bg=palette["card"])
        self._style_tables()
        self._draw_timeline()

    def _style_tables(self):
        palette = self._palette()
        style = ttk.Style(self)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass

        style.configure(
            "App.Treeview",
            background=palette["card"],
            fieldbackground=palette["card"],
            foreground=palette["text"],
            rowheight=30,
            borderwidth=0,
            font=(self.font_family, 10),
        )
        style.layout(
            "App.Treeview",
            [("App.Treeview.treearea", {"sticky": "nswe"})],
        )
        style.configure(
            "App.Treeview.Heading",
            background=palette["heading"],
            foreground=palette["muted"],
            relief="flat",
            borderwidth=0,
            padding=(8, 8),
            font=(self.font_family, 10, "bold"),
        )
        style.map(
            "App.Treeview.Heading",
            background=[("active", palette["heading"])],
        )
        style.map(
            "App.Treeview",
            background=[("selected", palette["selection"])],
            foreground=[("selected", palette["text"])],
        )

        for tree in (
            getattr(self, "dropped_tree", None),
            getattr(self, "stutter_tree", None),
            getattr(self, "fps_tree", None),
            getattr(self, "audio_tree", None),
        ):
            if tree is None:
                continue
            tree.tag_configure("odd", background=palette["row_alt"])
            tree.tag_configure("even", background=palette["card"])

    # ------------------------------------------------------------------ UI
    def _build_menu(self):
        menubar = tk.Menu(self)
        file_menu = tk.Menu(menubar, tearoff=False)
        file_menu.add_command(
            label="打开视频…", accelerator="Ctrl+O", command=self._browse
        )
        file_menu.add_command(label="清空缓存", command=self._clear_cache)
        file_menu.add_separator()
        file_menu.add_command(label="退出", command=self._on_close)
        menubar.add_cascade(label="文件", menu=file_menu)

        help_menu = tk.Menu(menubar, tearoff=False)
        help_menu.add_command(label="关于", command=self._show_about)
        menubar.add_cascade(label="帮助", menu=help_menu)
        self.configure(menu=menubar)
        self.bind("<Control-o>", lambda _event: self._browse())
        self.protocol("WM_DELETE_WINDOW", self._on_close)

    def _build_header(self):
        header = ctk.CTkFrame(
            self, fg_color=HEADER, corner_radius=0, height=88
        )
        header.grid(row=0, column=0, sticky="ew")
        header.grid_propagate(False)
        header.pack_propagate(False)

        monogram = ctk.CTkLabel(
            header,
            text="VS",
            width=48,
            height=48,
            corner_radius=14,
            fg_color=PRIMARY,
            text_color="#ffffff",
            font=ctk.CTkFont(
                family=self.font_family, size=17, weight="bold"
            ),
        )
        monogram.pack(side="left", padx=(24, 14), pady=20)

        title_box = ctk.CTkFrame(header, fg_color="transparent")
        title_box.pack(side="left", pady=16)
        ctk.CTkLabel(
            title_box,
            text="VIDEO SCANNER",
            text_color="#f8fafc",
            font=self.font_title,
        ).pack(anchor="w")
        ctk.CTkLabel(
            title_box,
            text="视频质量分析 · 丢帧 / 卡顿 / FPS / 音频",
            text_color="#94a3b8",
            font=self.font_subtitle,
        ).pack(anchor="w", pady=(1, 0))

        right = ctk.CTkFrame(header, fg_color="transparent")
        right.pack(side="right", padx=24)

        version = ctk.CTkLabel(
            right,
            text="v1.0",
            width=54,
            height=26,
            corner_radius=8,
            fg_color="#1e3a8a",
            text_color="#bfdbfe",
            font=ctk.CTkFont(
                family=self.font_family, size=10, weight="bold"
            ),
        )
        version.pack(side="right", padx=(14, 0))

        self.theme_switch = ctk.CTkSwitch(
            right,
            text="深色模式",
            variable=self.dark_var,
            onvalue=True,
            offvalue=False,
            command=self._toggle_theme,
            font=self.font_small,
            text_color="#cbd5e1",
            progress_color=PRIMARY,
            button_color="#f8fafc",
            button_hover_color="#e2e8f0",
            width=110,
        )
        self.theme_switch.pack(side="right", pady=2)

    def _build_body(self):
        body = ctk.CTkFrame(self, fg_color="transparent")
        body.grid(row=1, column=0, sticky="nsew", padx=18, pady=14)
        body.grid_columnconfigure(1, weight=1)
        body.grid_rowconfigure(0, weight=1)

        self.sidebar = ctk.CTkFrame(
            body,
            fg_color=SIDEBAR,
            corner_radius=16,
            width=198,
        )
        self.sidebar.grid(row=0, column=0, sticky="nsw", padx=(0, 14))
        self.sidebar.grid_propagate(False)
        self.sidebar.pack_propagate(False)

        ctk.CTkLabel(
            self.sidebar,
            text="工作区",
            text_color="#64748b",
            font=ctk.CTkFont(
                family=self.font_family, size=10, weight="bold"
            ),
        ).pack(anchor="w", padx=20, pady=(18, 8))

        for key, label in NAV_ITEMS:
            button = ctk.CTkButton(
                self.sidebar,
                text=label,
                anchor="w",
                height=38,
                corner_radius=9,
                fg_color="transparent",
                hover_color="#1e293b",
                text_color="#cbd5e1",
                font=self.font_body,
                command=lambda page_key=key: self._show_page(page_key),
            )
            button.pack(fill="x", padx=12, pady=2)
            self.nav_buttons[key] = button

        separator = ctk.CTkFrame(
            self.sidebar, fg_color="#1e293b", height=1, corner_radius=0
        )
        separator.pack(side="bottom", fill="x", padx=18, pady=(0, 10))

        self.version_label = ctk.CTkLabel(
            self.sidebar,
            text="v1.0 · Tama / MaruReplayTeam",
            text_color="#64748b",
            font=self.font_tiny,
            anchor="w",
        )
        self.version_label.pack(side="bottom", fill="x", padx=20, pady=(0, 14))

        self.about_button = ctk.CTkButton(
            self.sidebar,
            text="关于",
            anchor="w",
            height=34,
            corner_radius=8,
            fg_color="transparent",
            hover_color="#1e293b",
            text_color="#cbd5e1",
            font=self.font_small,
            command=self._show_about,
        )
        self.about_button.pack(side="bottom", fill="x", padx=12, pady=2)

        self.clear_cache_button = ctk.CTkButton(
            self.sidebar,
            text="清空缓存",
            anchor="w",
            height=34,
            corner_radius=8,
            fg_color="transparent",
            hover_color="#1e293b",
            text_color="#fca5a5",
            font=self.font_small,
            command=self._clear_cache,
        )
        self.clear_cache_button.pack(
            side="bottom", fill="x", padx=12, pady=2
        )

        main = ctk.CTkFrame(body, fg_color="transparent")
        main.grid(row=0, column=1, sticky="nsew")
        main.grid_columnconfigure(0, weight=1)
        main.grid_rowconfigure(3, weight=1)

        self._build_source_card(main)
        self._build_action_card(main)
        self._build_stats(main)

        self.content = ctk.CTkFrame(main, fg_color="transparent")
        self.content.grid(row=3, column=0, sticky="nsew", pady=(12, 0))
        self.content.grid_columnconfigure(0, weight=1)
        self.content.grid_rowconfigure(0, weight=1)

        self._build_overview_page()
        self.dropped_tree = self._build_event_page(
            "dropped",
            (
                ("idx", "序号", 60, "center"),
                ("frame", "帧号", 90, "center"),
                ("time", "时间点", 150, "w"),
                ("confidence", "置信度", 110, "center"),
            ),
        )
        self.stutter_tree = self._build_event_page(
            "stutter",
            (
                ("idx", "序号", 60, "center"),
                ("frame", "帧号", 90, "center"),
                ("time", "时间点", 150, "w"),
                ("duration", "持续时长 (ms)", 150, "center"),
                ("severity", "严重度", 110, "center"),
            ),
        )
        self.fps_tree = self._build_event_page(
            "fps",
            (
                ("idx", "序号", 60, "center"),
                ("frame", "帧号", 90, "center"),
                ("time", "时间点", 150, "w"),
                ("current", "当前 FPS", 110, "center"),
                ("target", "目标 FPS", 110, "center"),
                ("duration", "持续 (ms)", 110, "center"),
            ),
        )
        self.audio_tree = self._build_event_page(
            "audio",
            (
                ("idx", "序号", 60, "center"),
                ("type", "类型", 110, "w"),
                ("time", "时间点", 150, "w"),
                ("duration", "时长 (ms)", 110, "center"),
                ("severity", "严重度", 110, "center"),
            ),
        )
        self._build_log_page()
        self._style_tables()

    def _build_source_card(self, parent):
        card = ctk.CTkFrame(
            parent,
            fg_color=CARD,
            corner_radius=16,
            border_width=1,
            border_color=BORDER,
        )
        card.grid(row=0, column=0, sticky="ew")

        inner = ctk.CTkFrame(card, fg_color="transparent")
        inner.pack(fill="both", expand=True, padx=18, pady=14)
        inner.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(
            inner,
            text="视频文件",
            text_color=TEXT,
            font=self.font_h2,
            anchor="w",
        ).grid(row=0, column=0, sticky="w")

        self.path_entry = ctk.CTkEntry(
            inner,
            textvariable=self.path_var,
            placeholder_text="选择视频文件路径…",
            height=38,
            corner_radius=9,
            fg_color=INPUT_BG,
            border_color=BORDER,
            text_color=TEXT,
            font=self.font_body,
        )
        self.path_entry.grid(row=0, column=1, sticky="ew", padx=12)
        self.path_entry.bind("<Return>", lambda _event: self._start_analysis())

        self.browse_button = ctk.CTkButton(
            inner,
            text="浏览",
            width=84,
            height=38,
            corner_radius=9,
            fg_color="#334155",
            hover_color="#475569",
            text_color="#f8fafc",
            font=self.font_body,
            command=self._browse,
        )
        self.browse_button.grid(row=0, column=2, sticky="e")

        options = ctk.CTkFrame(inner, fg_color="transparent")
        options.grid(
            row=1, column=0, columnspan=3, sticky="ew", pady=(12, 0)
        )

        for text, variable in (
            ("强制 CPU", self.cpu_var),
            ("调试输出", self.debug_var),
            ("忽略缓存", self.ignore_cache_var),
        ):
            ctk.CTkCheckBox(
                options,
                text=text,
                variable=variable,
                font=self.font_small,
                text_color=TEXT,
                fg_color=PRIMARY,
                hover_color=PRIMARY_HOVER,
                border_color=MUTED,
                checkmark_color="#ffffff",
                corner_radius=4,
                checkbox_width=18,
                checkbox_height=18,
            ).pack(side="left", padx=(0, 16))

        ctk.CTkLabel(
            options,
            text="音频灵敏度",
            text_color=MUTED,
            font=self.font_small,
        ).pack(side="left", padx=(4, 6))

        self.sensitivity_box = ctk.CTkComboBox(
            options,
            values=["0.5", "1.0", "1.5", "2.0", "3.0", "5.0"],
            variable=self.sensitivity_var,
            width=86,
            height=30,
            corner_radius=8,
            fg_color=INPUT_BG,
            border_color=BORDER,
            button_color="#334155",
            button_hover_color="#475569",
            dropdown_fg_color=CARD,
            dropdown_hover_color=("#e2e8f0", "#1e293b"),
            dropdown_text_color=TEXT,
            text_color=TEXT,
            font=self.font_small,
            dropdown_font=self.font_small,
        )
        self.sensitivity_box.pack(side="left")

        ctk.CTkLabel(
            options,
            text="0.1 - 5.0",
            text_color="#64748b",
            font=self.font_tiny,
        ).pack(side="left", padx=(6, 0))

        ctk.CTkLabel(
            options,
            text="MP4 / AVI / MOV / MKV",
            text_color="#64748b",
            font=self.font_tiny,
        ).pack(side="right")

    def _build_action_card(self, parent):
        card = ctk.CTkFrame(
            parent,
            fg_color=CARD,
            corner_radius=16,
            border_width=1,
            border_color=BORDER,
        )
        card.grid(row=1, column=0, sticky="ew", pady=(10, 0))

        inner = ctk.CTkFrame(card, fg_color="transparent")
        inner.pack(fill="both", expand=True, padx=18, pady=14)

        row = ctk.CTkFrame(inner, fg_color="transparent")
        row.pack(fill="x")

        self.start_button = ctk.CTkButton(
            row,
            text="开始分析",
            width=132,
            height=40,
            corner_radius=10,
            fg_color=PRIMARY,
            hover_color=PRIMARY_HOVER,
            text_color="#ffffff",
            text_color_disabled="#94a3b8",
            font=ctk.CTkFont(
                family=self.font_family, size=12, weight="bold"
            ),
            command=self._start_analysis,
        )
        self.start_button.pack(side="left")

        self.cancel_button = ctk.CTkButton(
            row,
            text="取消",
            width=88,
            height=40,
            corner_radius=10,
            fg_color="transparent",
            hover_color=("#e2e8f0", "#1e293b"),
            border_width=1,
            border_color=BORDER,
            text_color=("#334155", "#cbd5e1"),
            text_color_disabled=("#cbd5e1", "#334155"),
            font=self.font_body,
            state="disabled",
            command=self._cancel_analysis,
        )
        self.cancel_button.pack(side="left", padx=10)

        ctk.CTkLabel(
            row,
            text="结果会自动缓存，重复分析更快",
            text_color="#64748b",
            font=self.font_tiny,
        ).pack(side="right")

        self.progress = ctk.CTkProgressBar(
            inner,
            height=8,
            corner_radius=4,
            fg_color=CARD2,
            progress_color=PRIMARY,
        )
        self.progress.set(0)
        self.progress.pack(fill="x", pady=(12, 0))

        status_row = ctk.CTkFrame(inner, fg_color="transparent")
        status_row.pack(fill="x", pady=(6, 0))

        self.status_label = ctk.CTkLabel(
            status_row,
            textvariable=self.status_var,
            text_color=MUTED,
            font=self.font_small,
            anchor="w",
        )
        self.status_label.pack(side="left")

        ctk.CTkLabel(
            status_row,
            textvariable=self.progress_var,
            text_color=MUTED,
            font=ctk.CTkFont(
                family=self.font_family, size=10, weight="bold"
            ),
            anchor="e",
        ).pack(side="right")

    def _build_stats(self, parent):
        stats = ctk.CTkFrame(parent, fg_color="transparent")
        stats.grid(row=2, column=0, sticky="ew", pady=(10, 0))
        for column in range(4):
            stats.grid_columnconfigure(column, weight=1)

        specs = (
            ("dropped", "丢帧", "DROPPED", RED),
            ("stutter", "卡顿事件", "STUTTER", ORANGE),
            ("fps", "FPS 下降", "FPS DROP", PURPLE),
            ("audio", "音频问题", "AUDIO", BLUE),
        )
        for column, (key, title, caption, color) in enumerate(specs):
            card = ctk.CTkFrame(
                stats,
                fg_color=CARD,
                corner_radius=16,
                border_width=1,
                border_color=BORDER,
                height=104,
            )
            card.grid(
                row=0,
                column=column,
                sticky="nsew",
                padx=(0 if column == 0 else 10, 0),
            )
            card.grid_propagate(False)
            card.pack_propagate(False)

            accent = ctk.CTkFrame(
                card,
                fg_color=color,
                width=4,
                corner_radius=2,
            )
            accent.pack(side="left", fill="y", padx=(14, 0), pady=14)

            inner = ctk.CTkFrame(card, fg_color="transparent")
            inner.pack(
                side="left", fill="both", expand=True, padx=12, pady=9
            )

            value_label = ctk.CTkLabel(
                inner,
                textvariable=self.stat_vars[key],
                text_color=color,
                font=self.font_stat,
                anchor="w",
            )
            value_label.pack(anchor="w")
            ctk.CTkLabel(
                inner,
                text=title,
                text_color=TEXT,
                font=self.font_small,
                anchor="w",
            ).pack(anchor="w")
            ctk.CTkLabel(
                inner,
                text=caption,
                text_color="#64748b",
                font=self.font_tiny,
                anchor="w",
            ).pack(anchor="w")
            self.stat_labels[key] = (value_label, color)

    def _build_overview_page(self):
        page = ctk.CTkFrame(self.content, fg_color="transparent")
        page.grid(row=0, column=0, sticky="nsew")
        page.grid_columnconfigure(0, weight=1)
        page.grid_rowconfigure(1, weight=1)
        self.pages["overview"] = page
        self.overview_page = page

        info_card = ctk.CTkFrame(
            page,
            fg_color=CARD,
            corner_radius=16,
            border_width=1,
            border_color=BORDER,
        )
        info_card.grid(row=0, column=0, sticky="ew")

        inner = ctk.CTkFrame(info_card, fg_color="transparent")
        inner.pack(fill="x", padx=18, pady=14)

        self.file_name_label = ctk.CTkLabel(
            inner,
            text="未选择视频",
            text_color=TEXT,
            font=ctk.CTkFont(
                family=self.font_family, size=15, weight="bold"
            ),
            anchor="w",
        )
        self.file_name_label.pack(fill="x")

        meta = ctk.CTkFrame(inner, fg_color="transparent")
        meta.pack(fill="x", pady=(8, 0))
        for column, (key, title) in enumerate(
            (
                ("resolution", "分辨率"),
                ("codec", "编码"),
                ("fps", "帧率"),
                ("duration", "时长"),
                ("frames", "帧数"),
                ("size", "文件大小"),
            )
        ):
            meta.grid_columnconfigure(column, weight=1)
            block = ctk.CTkFrame(meta, fg_color="transparent")
            block.grid(row=0, column=column, sticky="w")
            ctk.CTkLabel(
                block,
                text=title,
                text_color=MUTED,
                font=self.font_tiny,
                anchor="w",
            ).pack(anchor="w")
            ctk.CTkLabel(
                block,
                textvariable=self.info_vars[key],
                text_color=TEXT,
                font=self.font_value,
                anchor="w",
            ).pack(anchor="w", pady=(1, 0))

        timeline_card = ctk.CTkFrame(
            page,
            fg_color=CARD,
            corner_radius=16,
            border_width=1,
            border_color=BORDER,
        )
        timeline_card.grid(row=1, column=0, sticky="nsew", pady=(10, 0))

        head = ctk.CTkFrame(timeline_card, fg_color="transparent")
        head.pack(fill="x", padx=16, pady=(12, 4))
        ctk.CTkLabel(
            head,
            text="事件时间线",
            text_color=TEXT,
            font=self.font_h2,
            anchor="w",
        ).pack(side="left")

        for label, color in (
            ("音频", BLUE),
            ("FPS 下降", PURPLE),
            ("卡顿", ORANGE),
            ("丢帧", RED),
        ):
            ctk.CTkLabel(
                head,
                text="● " + label,
                text_color=color,
                font=self.font_tiny,
            ).pack(side="right", padx=(10, 0))

        palette = self._palette()
        self.timeline = tk.Canvas(
            timeline_card,
            bg=palette["card"],
            highlightthickness=0,
            bd=0,
            height=220,
        )
        self.timeline.pack(
            fill="both", expand=True, padx=12, pady=(0, 10)
        )
        self.timeline.bind("<Configure>", self._draw_timeline)

    def _build_event_page(self, key, columns):
        page = ctk.CTkFrame(self.content, fg_color="transparent")
        page.grid(row=0, column=0, sticky="nsew")
        page.grid_columnconfigure(0, weight=1)
        page.grid_rowconfigure(1, weight=1)
        self.pages[key] = page

        head = ctk.CTkFrame(page, fg_color="transparent")
        head.grid(row=0, column=0, sticky="ew", pady=(0, 6))
        ctk.CTkLabel(
            head,
            textvariable=self.count_vars[key],
            text_color=MUTED,
            font=self.font_small,
            anchor="w",
        ).pack(side="left")

        table_card = ctk.CTkFrame(
            page,
            fg_color=CARD,
            corner_radius=16,
            border_width=1,
            border_color=BORDER,
        )
        table_card.grid(row=1, column=0, sticky="nsew")

        inner = ctk.CTkFrame(
            table_card, fg_color=CARD, corner_radius=0
        )
        inner.pack(fill="both", expand=True, padx=10, pady=10)

        tree = ttk.Treeview(
            inner,
            columns=[column[0] for column in columns],
            show="headings",
            selectmode="browse",
            style="App.Treeview",
        )
        for column_key, heading, width, anchor in columns:
            tree.heading(column_key, text=heading, anchor=anchor)
            tree.column(
                column_key, width=width, anchor=anchor, stretch=True
            )

        scrollbar = ctk.CTkScrollbar(
            inner,
            command=tree.yview,
            width=10,
            fg_color=CARD,
            button_color=("#cbd5e1", "#334155"),
            button_hover_color=("#94a3b8", "#475569"),
        )
        tree.configure(yscrollcommand=scrollbar.set)
        tree.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y", padx=(6, 0))

        palette = self._palette()
        tree.tag_configure("odd", background=palette["row_alt"])
        tree.tag_configure("even", background=palette["card"])
        return tree

    def _build_log_page(self):
        page = ctk.CTkFrame(self.content, fg_color="transparent")
        page.grid(row=0, column=0, sticky="nsew")
        page.grid_columnconfigure(0, weight=1)
        page.grid_rowconfigure(1, weight=1)
        self.pages["log"] = page
        self.log_page = page

        head = ctk.CTkFrame(page, fg_color="transparent")
        head.grid(row=0, column=0, sticky="ew", pady=(0, 6))
        ctk.CTkLabel(
            head,
            text="运行日志",
            text_color=TEXT,
            font=self.font_h2,
            anchor="w",
        ).pack(side="left")
        ctk.CTkLabel(
            head,
            text="分析器与 MoviePy / OpenCV 的输出",
            text_color="#64748b",
            font=self.font_tiny,
        ).pack(side="right")

        self.log_text = ctk.CTkTextbox(
            page,
            wrap="word",
            font=self.font_mono,
            fg_color=("#0b1220", "#070d18"),
            text_color="#cbd5e1",
            border_width=1,
            border_color=BORDER,
            corner_radius=14,
            scrollbar_button_color=("#334155", "#334155"),
            scrollbar_button_hover_color=("#475569", "#475569"),
        )
        self.log_text.grid(row=1, column=0, sticky="nsew")
        self.log_text.tag_config("warn", foreground="#fbbf24")
        self.log_text.tag_config("error", foreground="#f87171")
        self.log_text.tag_config("ok", foreground="#4ade80")
        self.log_text.tag_config("info", foreground="#93c5fd")
        self.log_text.configure(state="disabled")

    # ------------------------------------------------------------- layout
    def _center_window(self):
        width, height = 1240, 900
        screen_width = self.winfo_screenwidth()
        screen_height = self.winfo_screenheight()
        x = max(0, (screen_width - width) // 2)
        y = max(0, (screen_height - height) // 2 - 20)
        self.geometry(f"{width}x{height}+{x}+{y}")

    def _set_icon(self):
        icon_path = BASE_DIR / "icon.ico"
        if not icon_path.exists():
            return
        try:
            self.iconbitmap(default=str(icon_path))
            return
        except tk.TclError:
            pass
        try:
            logo_path = BASE_DIR / "docs" / "logo.png"
            if logo_path.exists():
                image = tk.PhotoImage(file=str(logo_path))
                self.iconphoto(True, image)
                self._icon_image = image
        except tk.TclError:
            pass

    def _show_page(self, key):
        if key not in self.pages:
            return
        for page_key, page in self.pages.items():
            if page_key == key:
                page.grid()
            else:
                page.grid_remove()
        self.current_page = key

        for button_key, button in self.nav_buttons.items():
            if button_key == key:
                button.configure(
                    fg_color=PRIMARY,
                    hover_color=PRIMARY_HOVER,
                    text_color="#ffffff",
                )
            else:
                button.configure(
                    fg_color="transparent",
                    hover_color="#1e293b",
                    text_color="#cbd5e1",
                )

        if key == "overview":
            self.after(20, self._draw_timeline)

    # ------------------------------------------------------------- actions
    def _browse(self):
        if self.running:
            messagebox.showwarning(
                "分析进行中", "请等待当前分析完成后再选择视频。"
            )
            return
        path = filedialog.askopenfilename(
            title="选择视频文件",
            filetypes=(
                ("视频文件", "*.mp4 *.avi *.mov *.mkv"),
                ("所有文件", "*.*"),
            ),
        )
        if path:
            self.set_video(path)

    def set_video(self, path):
        self.path_var.set(path)
        self._reset_results(Path(path).name)
        self.status_label.configure(text_color=MUTED)
        self.status_var.set("已选择视频，点击“开始分析”")

    def _set_running_state(self, running):
        if running:
            self.start_button.configure(
                state="disabled",
                fg_color=("#93c5fd", "#1e3a8a"),
            )
            self.cancel_button.configure(state="normal")
            self.clear_cache_button.configure(state="disabled")
            self.path_entry.configure(state="disabled")
            self.browse_button.configure(state="disabled")
        else:
            self.start_button.configure(
                state="normal",
                fg_color=PRIMARY,
                text_color="#ffffff",
            )
            self.cancel_button.configure(state="disabled")
            self.clear_cache_button.configure(state="normal")
            self.path_entry.configure(state="normal")
            self.browse_button.configure(state="normal")

    def _start_analysis(self):
        if self.running:
            return

        path = self.path_var.get().strip().strip('"')
        if not path:
            messagebox.showwarning(
                "未选择视频", "请先选择要分析的视频文件。"
            )
            return

        file_path = Path(path)
        if not file_path.exists():
            messagebox.showerror("文件不存在", f"找不到视频文件：\n{path}")
            return
        if file_path.suffix.lower() not in VIDEO_EXTENSIONS:
            messagebox.showerror(
                "不支持的格式",
                "支持的格式：.mp4、.avi、.mov、.mkv",
            )
            return

        try:
            sensitivity = float(self.sensitivity_var.get())
        except ValueError:
            messagebox.showerror(
                "参数错误", "音频灵敏度必须是数字（0.1 - 5.0）。"
            )
            return
        if not 0.1 <= sensitivity <= 5.0:
            messagebox.showerror(
                "参数错误", "音频灵敏度必须在 0.1 到 5.0 之间。"
            )
            return

        self.running = True
        self.cancel_event.clear()
        self._set_running_state(True)
        self.status_var.set("正在加载分析引擎…")
        self.status_label.configure(text_color=MUTED)
        self._set_progress(0)
        self._reset_results(file_path.name)
        self._show_page("overview")
        self._clear_log()
        self._append_log(
            f"[{time.strftime('%H:%M:%S')}] 开始分析：{file_path}\n",
            "info",
        )

        self.worker_thread = threading.Thread(
            target=self._analyze_worker,
            args=(
                str(file_path),
                not self.cpu_var.get(),
                self.debug_var.get(),
                sensitivity,
                self.ignore_cache_var.get(),
            ),
            daemon=True,
        )
        self.worker_thread.start()

    def _cancel_analysis(self):
        if not self.running:
            return
        self.cancel_event.set()
        self.cancel_button.configure(state="disabled")
        self.status_var.set("正在取消分析…")

    def _analyze_worker(
        self, path, use_gpu, debug, sensitivity, ignore_cache
    ):
        started = time.time()
        writer = _QueueWriter(self.message_queue)
        try:
            with redirect_stdout(writer), redirect_stderr(writer):
                from video_analyzer import VideoAnalyzer, AnalysisCancelled
                import cv2

                if self.cancel_event.is_set():
                    raise _Cancelled()

                self.message_queue.put(
                    {"kind": "status", "text": "正在读取视频信息…"}
                )
                analyzer = VideoAnalyzer(
                    path,
                    use_gpu=use_gpu,
                    debug=debug,
                    audio_sensitivity=sensitivity,
                    progress_callback=self._worker_progress,
                )

                if ignore_cache:
                    cache_path = analyzer._get_cache_path()
                    if cache_path.exists():
                        cache_path.unlink()

                if self.cancel_event.is_set():
                    raise _Cancelled()

                if (
                    not ignore_cache
                    and analyzer._get_cache_path().exists()
                ):
                    self.message_queue.put(
                        {
                            "kind": "status",
                            "text": "命中缓存，正在加载结果…",
                        }
                    )

                results = analyzer.analyze_video_quality()

                cap = analyzer.cap
                codec = int(cap.get(cv2.CAP_PROP_FOURCC))
                codec_text = "".join(
                    chr((codec >> 8 * index) & 0xFF)
                    for index in range(4)
                )
                codec_text = "".join(
                    char for char in codec_text if char.isprintable()
                ).strip()

                info = {
                    "file_name": os.path.basename(path),
                    "resolution": (
                        f"{int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))}"
                        f"x{int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))}"
                    ),
                    "codec": codec_text or "未知",
                    "fps": float(analyzer.fps or 0),
                    "duration": float(analyzer.duration or 0),
                    "frame_count": int(analyzer.frame_count or 0),
                    "size_mb": os.path.getsize(path) / (1024 * 1024),
                }
                cap.release()

            if self.cancel_event.is_set():
                raise _Cancelled()

            self.message_queue.put(
                {
                    "kind": "done",
                    "results": results,
                    "info": info,
                    "elapsed": time.time() - started,
                }
            )
        except Exception as exc:
            if type(exc).__name__ == "AnalysisCancelled" or isinstance(
                exc, _Cancelled
            ):
                self.message_queue.put({"kind": "cancelled"})
            else:
                self.message_queue.put(
                    {
                        "kind": "error",
                        "message": str(exc) or type(exc).__name__,
                        "traceback": traceback.format_exc(),
                    }
                )

    def _worker_progress(self, stage, current, total):
        if self.cancel_event.is_set():
            raise _Cancelled()
        self.message_queue.put(
            {
                "kind": "progress",
                "stage": stage,
                "current": current,
                "total": total,
            }
        )

    # -------------------------------------------------------------- results
    def _reset_results(self, file_name):
        self.payload = None
        self.file_name_label.configure(text=file_name)
        for variable in self.info_vars.values():
            variable.set("–")
        for variable in self.stat_vars.values():
            variable.set("–")
        for label, color in self.stat_labels.values():
            label.configure(text_color=color)
        for variable in self.count_vars.values():
            variable.set("共 0 条事件")
        for tree in (
            self.dropped_tree,
            self.stutter_tree,
            self.fps_tree,
            self.audio_tree,
        ):
            for item in tree.get_children():
                tree.delete(item)
        self._draw_timeline()

    def _render_results(self, payload):
        self.payload = payload
        info = payload["info"]
        results = payload["results"]

        self.file_name_label.configure(text=info["file_name"])
        self.info_vars["resolution"].set(info["resolution"])
        self.info_vars["codec"].set(info["codec"])
        self.info_vars["fps"].set(f"{info['fps']:.2f}")
        self.info_vars["duration"].set(
            str(timedelta(seconds=int(info["duration"])))
        )
        self.info_vars["frames"].set(f"{info['frame_count']:,}")
        self.info_vars["size"].set(f"{info['size_mb']:.2f} MB")

        dropped = results.get("dropped_frames", [])
        stutter = results.get("stutter_events", [])
        fps_drops = results.get("fps_drops", [])
        audio = results.get("audio_glitches", [])

        self._update_stat("dropped", len(dropped))
        self._update_stat("stutter", len(stutter))
        self._update_stat("fps", len(fps_drops))
        self._update_stat("audio", len(audio))

        self.count_vars["dropped"].set(f"共 {len(dropped)} 条事件")
        self.count_vars["stutter"].set(f"共 {len(stutter)} 条事件")
        self.count_vars["fps"].set(f"共 {len(fps_drops)} 条事件")
        losses = sum(1 for item in audio if item.get("type") == "loss")
        self.count_vars["audio"].set(
            f"共 {len(audio)} 条事件（丢失 {losses} / 毛刺 {len(audio) - losses}）"
        )

        self._fill_tree(
            self.dropped_tree,
            [
                (
                    index,
                    item.get("frame", "–"),
                    item.get("timestamp", "–"),
                    f"{item.get('confidence', 0):.2f}",
                )
                for index, item in enumerate(dropped, 1)
            ],
        )
        self._fill_tree(
            self.stutter_tree,
            [
                (
                    index,
                    item.get("frame", "–"),
                    item.get("timestamp", "–"),
                    f"{item.get('duration', 0):.1f}",
                    f"{item.get('severity', 0):.2f}",
                )
                for index, item in enumerate(stutter, 1)
            ],
        )
        self._fill_tree(
            self.fps_tree,
            [
                (
                    index,
                    item.get("frame", "–"),
                    item.get("timestamp", "–"),
                    f"{item.get('current_fps', 0):.1f}",
                    f"{info['fps']:.1f}",
                    f"{item.get('duration', 0):.0f}",
                )
                for index, item in enumerate(fps_drops, 1)
            ],
        )
        self._fill_tree(
            self.audio_tree,
            [
                (
                    index,
                    "音频丢失" if item.get("type") == "loss" else "音频毛刺",
                    item.get("timestamp", "–"),
                    (
                        f"{item.get('duration_ms', 0):.1f}"
                        if "duration_ms" in item
                        else "–"
                    ),
                    f"{item.get('severity', 0):.2f}",
                )
                for index, item in enumerate(audio, 1)
            ],
        )

        self._draw_timeline()

    def _update_stat(self, key, count):
        self.stat_vars[key].set(str(count))
        label, color = self.stat_labels[key]
        label.configure(text_color=GREEN if count == 0 else color)

    def _fill_tree(self, tree, rows):
        for item in tree.get_children():
            tree.delete(item)
        for index, row in enumerate(rows[:5000]):
            tree.insert(
                "",
                "end",
                values=row,
                tags=("odd",) if index % 2 else ("even",),
            )

    def _draw_timeline(self, _event=None):
        canvas = getattr(self, "timeline", None)
        if canvas is None:
            return
        canvas.delete("all")

        width = canvas.winfo_width()
        height = canvas.winfo_height()
        if width < 60 or height < 60:
            return

        palette = self._palette()
        if not self.payload:
            canvas.create_text(
                width / 2,
                height / 2,
                text="分析完成后在这里显示事件时间线",
                fill=palette["muted"],
                font=(self.font_family, 10),
            )
            return

        if height < 130:
            canvas.create_text(
                width / 2,
                height / 2,
                text="窗口高度不足，放大后查看时间线",
                fill=palette["muted"],
                font=(self.font_family, 10),
            )
            return

        info = self.payload["info"]
        results = self.payload["results"]
        duration = info.get("duration", 0)
        if duration <= 0:
            canvas.create_text(
                width / 2,
                height / 2,
                text="无法获取视频时长",
                fill=palette["muted"],
                font=(self.font_family, 10),
            )
            return

        left = 76
        right = width - 20
        top = 16
        bottom_pad = 28
        rows = (
            ("丢帧", palette["drop"], results.get("dropped_frames", [])),
            ("卡顿", palette["stutter"], results.get("stutter_events", [])),
            ("FPS 下降", palette["fps"], results.get("fps_drops", [])),
            ("音频", palette["audio"], results.get("audio_glitches", [])),
        )

        track_height = max(40, height - top - bottom_pad)
        row_gap = track_height / len(rows)
        axis_y = top + track_height
        mark_half = min(8, max(4, row_gap / 3))

        for fraction in (0, 0.25, 0.5, 0.75, 1):
            x = left + (right - left) * fraction
            canvas.create_line(
                x, top - 4, x, axis_y, fill=palette["grid"], width=1
            )
            canvas.create_text(
                x,
                axis_y + 12,
                text=_format_seconds(duration * fraction),
                fill=palette["muted"],
                font=(self.font_family, 8),
            )

        for row_index, (label, color, events) in enumerate(rows):
            y = top + row_gap * (row_index + 0.5)
            canvas.create_text(
                12,
                y,
                text=label,
                anchor="w",
                fill=palette["muted"],
                font=(self.font_family, 9),
            )
            canvas.create_line(
                left, y, right, y, fill=palette["grid"], width=2
            )

            positions = set()
            for event in events:
                seconds = _event_seconds(event)
                if seconds is None:
                    continue
                x = left + (
                    min(max(seconds, 0), duration) / duration
                ) * (right - left)
                positions.add(int(round(x)))

            if not positions:
                canvas.create_text(
                    left + 8,
                    y,
                    text="无",
                    anchor="w",
                    fill=palette["muted"],
                    font=(self.font_family, 8),
                )
                continue

            for x in sorted(positions):
                canvas.create_rectangle(
                    x - 1.5,
                    y - mark_half,
                    x + 1.5,
                    y + mark_half,
                    fill=color,
                    outline="",
                )

    # ------------------------------------------------------------------ log
    def _clear_log(self):
        self.log_text.configure(state="normal")
        self.log_text.delete("1.0", "end")
        self.log_text.configure(state="disabled")

    def _append_log(self, text, tag=None):
        if not text:
            return
        self.log_text.configure(state="normal")
        if tag:
            self.log_text.insert("end", text, tag)
        else:
            for line in text.splitlines(keepends=True):
                lowered = line.lower()
                if "warning" in lowered:
                    self.log_text.insert("end", line, "warn")
                elif "error" in lowered or "traceback" in lowered:
                    self.log_text.insert("end", line, "error")
                else:
                    self.log_text.insert("end", line)
        self.log_text.see("end")

        line_count = int(self.log_text.index("end-1c").split(".")[0])
        if line_count > 2500:
            self.log_text.delete("1.0", f"{line_count - 2000}.0")
        self.log_text.configure(state="disabled")

    # ---------------------------------------------------------------- queue
    def _poll_queue(self):
        logs = []
        try:
            while True:
                message = self.message_queue.get_nowait()
                kind = message.get("kind")
                if kind == "log":
                    logs.append(message.get("text", ""))
                elif kind == "status":
                    self.status_var.set(message.get("text", ""))
                elif kind == "progress":
                    self._handle_progress(message)
                elif kind == "done":
                    if logs:
                        self._append_log("".join(logs))
                        logs = []
                    self._handle_done(message)
                elif kind == "error":
                    if logs:
                        self._append_log("".join(logs))
                        logs = []
                    self._handle_error(message)
                elif kind == "cancelled":
                    if logs:
                        self._append_log("".join(logs))
                        logs = []
                    self._handle_cancelled()
        except queue.Empty:
            pass

        if logs:
            self._append_log("".join(logs))

        try:
            self.after(80, self._poll_queue)
        except tk.TclError:
            pass

    def _handle_progress(self, message):
        stage = message.get("stage")
        current = message.get("current", 0)
        total = message.get("total", 1)
        label, start, span = STAGE_INFO.get(
            stage, ("正在分析", 0, 100)
        )
        fraction = (current / total) if total else 0
        percent = start + span * fraction
        self._set_progress(percent)
        self.status_var.set(f"{label}…")

    def _handle_done(self, message):
        self.running = False
        self._set_running_state(False)
        try:
            self._render_results(message)
        except Exception:
            self._handle_error(
                {
                    "message": "分析已完成，但结果展示失败。",
                    "traceback": traceback.format_exc(),
                }
            )
            return
        self._set_progress(100)
        self.status_var.set(
            f"分析完成 · 用时 {message.get('elapsed', 0):.1f} 秒"
        )
        self.status_label.configure(text_color=GREEN)
        self._show_page("overview")
        self._append_log(
            f"\n[{time.strftime('%H:%M:%S')}] 分析完成，用时 "
            f"{message.get('elapsed', 0):.1f} 秒\n",
            "ok",
        )

    def _handle_error(self, message):
        self.running = False
        self._set_running_state(False)
        self.status_var.set("分析失败")
        self.status_label.configure(text_color=RED)
        self._append_log("\n" + message.get("traceback", ""), "error")
        self._show_page("log")
        messagebox.showerror(
            "分析失败", message.get("message", "未知错误")
        )

    def _handle_cancelled(self):
        self.running = False
        self._set_running_state(False)
        self.status_var.set("已取消分析")
        self.status_label.configure(text_color=MUTED)
        self._append_log("\n分析已取消。\n", "warn")

    def _set_progress(self, value):
        value = max(0, min(100, value))
        self.progress.set(value / 100)
        self.progress_var.set(f"{int(value)}%")

    # -------------------------------------------------------------- helpers
    def _clear_cache(self):
        if self.running:
            messagebox.showwarning(
                "分析进行中", "请等待分析完成后再清理缓存。"
            )
            return
        cache_dir = BASE_DIR / "cache"
        files = list(cache_dir.glob("*.json")) if cache_dir.exists() else []
        if not files:
            messagebox.showinfo("缓存", "当前没有可清理的缓存。")
            return
        if not messagebox.askyesno(
            "清空缓存", f"确定删除 {len(files)} 个缓存文件吗？"
        ):
            return
        removed = 0
        for cache_file in files:
            try:
                cache_file.unlink()
                removed += 1
            except OSError:
                pass
        self.status_var.set(f"已清理 {removed} 个缓存文件")
        self._append_log(f"已清理 {removed} 个缓存文件。\n", "info")
        messagebox.showinfo("缓存", f"已清理 {removed} 个缓存文件。")

    def _show_about(self):
        messagebox.showinfo(
            "关于 Video Scanner",
            "Video Scanner v1.0\n\n"
            "视频质量分析工具\n"
            "支持丢帧、卡顿、FPS 波动与音频问题检测。\n\n"
            "UI: CustomTkinter\n"
            "Made by Tama / MaruReplayTeam",
        )

    def _on_close(self):
        if self.running and not messagebox.askyesno(
            "退出", "分析仍在进行中，确定要退出吗？"
        ):
            return
        self.cancel_event.set()
        self.destroy()


def launch_gui(initial_path=None):
    if sys.stdout is None:
        sys.stdout = io.StringIO()
    if sys.stderr is None:
        sys.stderr = io.StringIO()

    app = VideoScannerApp()
    if initial_path:
        app.set_video(initial_path)
        app.after(500, app._start_analysis)
    app.mainloop()


if __name__ == "__main__":
    launch_gui(sys.argv[1] if len(sys.argv) > 1 else None)
