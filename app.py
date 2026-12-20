"""NeoN PC Monitor: dashboard window plus a desktop widget.

Palette from the user's portfolio (NeoN): near-black #0b0707, warm white #f3ece8, red #e1252f;
light theme #f6f3ef / #141111 / #c8141f. Sharp, chamfered panels on a grain texture.
"""
import ctypes
import getpass
import json
import os
import sys
import time
import tkinter as tk
import uuid
import winreg
from tkinter import colorchooser
from datetime import date, datetime, timedelta
from pathlib import Path

import matplotlib
import numpy as np
import win32api
import win32event
import win32gui
import winerror
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
from matplotlib.figure import Figure
from PIL import Image, ImageTk

import anomaly
import duck
from livechart import LiveChart, spark
from power import PARTS, WHEN, cost, cycle_bounds
from sampler import (Sampler, app_daily, app_totals, connect, extra_totals, screen_time, session_starts, sessions,
                     totals)
from scene3d import DESK, GROUPS, KEYBOARDS, LEGS, MATERIALS, MODELS, PADS, PERIPHERALS, QUALITY, SHAPES, Scene, mix
from widget import ITEMS as WIDGET_ITEMS, SIZES as WIDGET_SIZES, DesktopWidget, DEFAULT as WIDGET_DEFAULT, render
from widget import publish, serve_screen
from worker import SessionTracker, Worker

FROZEN = getattr(sys, "frozen", False)  # running as the built NeoN PC Monitor.exe
HERE = Path(sys.executable).parent if FROZEN else Path(__file__).parent  # history and settings live here
CONFIG = HERE / "config.json"
DB = HERE / "usage.db"
MODEL_DIR = HERE / "model"  # the trained anomaly model (anomaly.py)
SHOW_EVENT = "PCPowerMonitor.Show"
APP_ID = "NeoN.PCPowerMonitor"
PROGRAMS = Path(os.environ["APPDATA"]) / r"Microsoft\Windows\Start Menu\Programs"
OLD_STARTUP = PROGRAMS / "Startup" / "PC Power Monitor.cmd"
STARTUP = PROGRAMS / "Startup" / "NeoN PC Monitor.lnk" if FROZEN else OLD_STARTUP


def shortcut(path, target, args=""):
    """A .lnk with the duck icon and the app's taskbar identity, so a pinned icon and the window group together."""
    import pythoncom
    import win32com.client
    from win32com.propsys import propsys, pscon
    from win32com.shell import shellcon
    lnk = win32com.client.Dispatch("WScript.Shell").CreateShortcut(str(path))
    lnk.TargetPath, lnk.Arguments, lnk.WorkingDirectory = str(target), args, str(HERE)
    lnk.IconLocation = f"{target},0" if FROZEN else str(HERE / "duck.ico")
    lnk.Description = "Tracks your PC's power use and what it costs"
    lnk.Save()
    try:
        store = propsys.SHGetPropertyStoreFromParsingName(str(path), None, shellcon.GPS_READWRITE,
                                                          propsys.IID_IPropertyStore)
        store.SetValue(pscon.PKEY_AppUserModel_ID, propsys.PROPVARIANTType(APP_ID, pythoncom.VT_LPWSTR))
        store.Commit()
    except Exception:
        pass  # the shortcut still works; only taskbar grouping of a pinned icon is affected


def install():
    """First run of the .exe: Start Menu entry, start with Windows, and retire the old script's startup file."""
    menu = PROGRAMS / "NeoN PC Monitor.lnk"
    if not menu.exists() or not STARTUP.exists() and not (HERE / ".no-autostart").exists():
        shortcut(menu, sys.executable)
        if not (HERE / ".no-autostart").exists():
            shortcut(STARTUP, sys.executable)
    OLD_STARTUP.unlink(missing_ok=True)

WHITE = "#ffffff"
FONT, DISPLAY, MONO = "Bahnschrift", "Bahnschrift SemiBold Condensed", "Cascadia Mono"

THEMES = {
    "dark": dict(page="#0b0707", side="#070404", side_sel="#1c1212", side_txt="#a3938f", card="#140d0d",
                 line="#3a2f2d", text="#f3ece8", text2="#a3938f", track="#2a2020", ink="#f3ece8", soft="#6a5a57",
                 tint="#7a2a2e", red="#e1252f", red_hi="#ff5a4f", entry="#0b0707", btn="#140d0d",
                 btn_hover="#2a2020", slab3d="#1d1414", grid3d="#2e2322", metal3d="#9a918e", body3d="#2c2323",
                 board3d="#2a1c1b", grain=7, fill_alpha=0.45, dim=0.4),
    "light": dict(page="#f6f3ef", side="#141111", side_sel="#2a2323", side_txt="#a3938f", card="#fdfcfa",
                  line="#d6cecb", text="#141111", text2="#6c605d", track="#e6e3e0", ink="#141111", soft="#cfc2be",
                  tint="#f5dcd8", red="#c8141f", red_hi="#e1252f", entry="#f6f3ef", btn="#fdfcfa",
                  btn_hover="#e6e3e0", slab3d="#e6e3e0", grid3d="#d6cecb", metal3d="#c4bdba", body3d="#3a3232",
                  board3d="#d3c9c5", grain=5, fill_alpha=0.32, dim=0.3),
}
T = {}
PART_INK = {}
PART_NAME = {"gpu": "GPU", "cpu": "CPU", "base": "Board, RAM, fans", "monitor": "Monitors", "psu_loss": "PSU loss"}

LABELS = {
    "cpu_name": "CPU model", "gpu_name": "GPU model", "monitor_name": "Monitors",
    "cpu_idle_w": "CPU idle (W)", "cpu_max_w": "CPU full load (W)",
    "gpu_idle_w": "GPU idle (W)", "gpu_max_w": "GPU full load (W)",
    "other_w": "Board, RAM, drives, fans (W)", "monitor_w": "Monitors (W)",
    "psu_efficiency": "PSU efficiency (0-1)",
    "rate_per_kwh": "Electricity rate per kWh", "currency": "Currency",
    "cycle_day": "Billing cycle starts on day (1-31)", "cycle_time": "Billing cycle start time (HH:MM)",
    "heavy_threshold": "Heavy load threshold (%)", "sample_seconds": "Sample every (s)",
}
TEXT_KEYS = {"cpu_name", "gpu_name", "monitor_name", "currency", "cycle_time"}
TILES = {"money": "Cycle cost", "now": "Drawing now", "energy": "Energy this cycle", "session": "Current session",
         "temps": "Temperatures"}
MODEL_LABEL = {k: f"{v[1]} · {v[0]}" for g in GROUPS for k, v in MODELS.items() if v[1] == g}
MODEL_KEY = {v: k for k, v in MODEL_LABEL.items()}


def scrollable(parent, bg):
    """A frame that scrolls with the mouse wheel when its content is taller than the space it has."""
    cv = tk.Canvas(parent, bg=bg, highlightthickness=0)
    inner = tk.Frame(cv, bg=bg)
    win = cv.create_window(0, 0, window=inner, anchor="nw")
    inner.bind("<Configure>", lambda e: cv.configure(scrollregion=(0, 0, 0, inner.winfo_reqheight())))
    cv.bind("<Configure>", lambda e: cv.itemconfigure(win, width=e.width))

    def wheel(e):
        if inner.winfo_reqheight() > cv.winfo_height():
            cv.yview_scroll(-1 if e.delta > 0 else 1, "units")
    cv.bind("<Enter>", lambda e: cv.bind_all("<MouseWheel>", wheel))
    cv.bind("<Leave>", lambda e: cv.unbind_all("<MouseWheel>"))
    cv.configure(yscrollincrement=20)
    return cv, inner


CARDS = {"setup": "3D setup", "parts": "Parts", "trace": "Power chart", "compare": "Gaming vs idle · cycles",
         "anomalies": "Anomalies"}
ACCENTS = {"Portfolio red": "#e1252f", "Ember": "#ff6a1a", "Volt": "#d4ff2a", "Ice": "#3d8bff", "Mint": "#19c37d",
           "Violet": "#8b5cf6"}
FPS = {"30": 30, "60": 60, "120": 120, "144": 144, "Unlimited": 0}
DEFAULTS = {"theme": "system", "cycle_day": 1, "cycle_time": "00:00", "cpu_name": "Ryzen 7 7700",
            "gpu_name": "RX 9060 XT", "monitor_name": "MSI MAG 245F + Acer SA222Q",
            "cpu_idle_w": 20.0, "cpu_max_w": 105.0, "gpu_idle_w": 15.0, "gpu_max_w": 200.0, "other_w": 35.0,
            "monitor_w": 25.0, "psu_efficiency": 0.85, "rate_per_kwh": 12.0, "currency": "PHP",
            "heavy_threshold": 50.0, "sample_seconds": 5.0,
            "fps": 60, "quality": "High", "fan_spin": True, "reduce_motion": False, "show_fps": False, "grain": True,
            "accent": None, "rgb": None, "extra_parts": [], "layout": {},
            "dashboard": {"tiles": [[k, True] for k in TILES], "cards": [[k, True] for k in CARDS]}}

EMPTY = ("all", 0, 0, 0, 0) + (0,) * len(PARTS) + (0,)
APP_ROW = 43  # px per app in History > Apps
HEAVY_KWH = 5 + len(PARTS)  # index of heavy-load kWh in a totals() row


def windows_is_dark():
    try:
        k = winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize")
        return winreg.QueryValueEx(k, "AppsUseLightTheme")[0] == 0
    except OSError:
        return False


def set_theme(dark, accent=None):
    T.clear()
    T.update(THEMES["dark" if dark else "light"], mono=MONO, display=DISPLAY)
    if accent:  # your accent colour in place of the portfolio red
        T["red"] = accent if dark else mix(accent, "#000000", 0.12)
        T["red_hi"] = mix(accent, "#ffffff", 0.3)
        T["tint"] = mix(T["page"], accent, 0.5 if dark else 0.18)
    T["on_red"] = mix(T["red"], "#ffffff", 0.78)
    PART_INK.update(cpu=T["red"], gpu=T["ink"], base=T["text2"], monitor=T["soft"], psu_loss=T["tint"])
    matplotlib.rcParams.update({
        "font.family": [FONT, "Segoe UI", "DejaVu Sans"], "font.size": 9,
        "figure.facecolor": T["card"], "axes.facecolor": T["card"], "savefig.facecolor": T["card"],
        "axes.edgecolor": T["line"], "axes.labelcolor": T["text2"], "text.color": T["text"],
        "xtick.color": T["text2"], "ytick.color": T["text2"], "grid.color": T["line"], "grid.linewidth": 0.8,
        "grid.linestyle": (0, (2, 3)), "axes.grid": True, "axes.grid.axis": "y", "axes.axisbelow": True,
        "axes.spines.top": False, "axes.spines.right": False, "axes.spines.left": False,
        "xtick.major.size": 0, "ytick.major.size": 0, "legend.frameon": False,
    })


def grain_image(base, amp, w=1920, h=1200):
    """Film grain plus faint diagonal etching: the page texture behind the panels (a Pillow image)."""
    rgb = np.array([int(base[i:i + 2], 16) for i in (1, 3, 5)], float)
    if not amp:
        return Image.new("RGB", (w, h), tuple(int(v) for v in rgb))
    rng = np.random.default_rng(7)
    n = rng.normal(0, amp, (h, w))
    yy, xx = np.mgrid[0:h, 0:w]
    n += ((xx + yy) % 7 == 0) * amp * 0.9
    return Image.fromarray(np.clip(rgb + n[..., None], 0, 255).astype(np.uint8))


def hm(secs):
    secs = int(secs or 0)
    return f"{secs // 3600}h {secs % 3600 // 60:02d}m"


def smooth(x, y, n=6):
    """Catmull-Rom curve through every reading, so the line flows but never invents a peak."""
    x, y = np.asarray(x, float), np.asarray(y, float)
    if len(x) < 3:
        return x, y
    p = np.vstack([np.r_[2 * x[0] - x[1], x, 2 * x[-1] - x[-2]], np.r_[2 * y[0] - y[1], y, 2 * y[-1] - y[-2]]])
    t = np.linspace(0, 1, n, endpoint=False)
    p0, p1, p2, p3 = p[:, :-3], p[:, 1:-2], p[:, 2:-1], p[:, 3:]
    a = 2 * p1
    b = p2 - p0
    c = 2 * p0 - 5 * p1 + 4 * p2 - p3
    d = -p0 + 3 * p1 - 3 * p2 + p3
    pts = 0.5 * (a[:, :, None] + b[:, :, None] * t + c[:, :, None] * t ** 2 + d[:, :, None] * t ** 3)
    xs = np.r_[pts[0].ravel(), x[-1]]
    ys = np.r_[pts[1].ravel(), y[-1]]
    return xs, np.clip(ys, 0, None)


def ease(cur, target, k=0.22):
    return target if abs(target - cur) < 1e-3 else cur + (target - cur) * k


def ease_dt(cur, target, dt, rate=8.0):
    """Frame-rate independent easing: the same motion at 30 fps or 144 fps."""
    return target if abs(target - cur) < 1e-4 else cur + (target - cur) * (1 - np.exp(-rate * dt))


def exe_icon(path, bg, size=24):
    """The program's own icon, drawn over the card colour, as a Pillow image (None if it has none)."""
    import win32con
    import win32gui
    import win32ui
    try:
        large, small = win32gui.ExtractIconEx(path, 0, 1)
    except Exception:
        return None
    if not large:
        return None
    for h in large[1:] + small:
        win32gui.DestroyIcon(h)
    hdc = win32ui.CreateDCFromHandle(win32gui.GetDC(0))
    mem = hdc.CreateCompatibleDC()
    bmp = win32ui.CreateBitmap()
    bmp.CreateCompatibleBitmap(hdc, 32, 32)
    mem.SelectObject(bmp)
    r, g, b = (int(bg[i:i + 2], 16) for i in (1, 3, 5))
    mem.FillSolidRect((0, 0, 32, 32), r | g << 8 | b << 16)
    win32gui.DrawIconEx(mem.GetHandleOutput(), 0, 0, large[0], 32, 32, 0, None, win32con.DI_NORMAL)
    img = Image.frombuffer("RGB", (32, 32), bmp.GetBitmapBits(True), "raw", "BGRX", 0, 1).resize((size, size), Image.LANCZOS)
    win32gui.DestroyIcon(large[0])
    mem.DeleteDC()
    win32gui.DeleteObject(bmp.GetHandle())
    return img


class Card(tk.Canvas):
    """A sharp panel with chamfered corners and a red notch. Put widgets in .body."""

    def __init__(self, parent, fill=None, outline=None, pad=18, cut=12):
        super().__init__(parent, bg=parent["bg"], highlightthickness=0, bd=0)
        self.fill, self.outline = fill or T["card"], outline or T["line"]
        self.pad, self.cut = pad, cut
        self.body = tk.Frame(self, bg=self.fill)
        self.win = self.create_window(pad, pad, window=self.body, anchor="nw")
        self.bind("<Configure>", self.paint)

    def paint(self, e=None):
        w, h, c = self.winfo_width() - 1, self.winfo_height() - 1, self.cut
        self.delete("bg")
        self.create_polygon(c, 0, w, 0, w, h - c, w - c, h, 0, h, 0, c, fill=self.fill, outline=self.outline, tags="bg")
        notch = WHITE if self.fill == T["red"] else T["red"]
        self.create_line(0, c, c, 0, fill=notch, width=3, tags="bg")
        self.create_line(w - c - 10, h - 3, w - c + 4, h - 3, fill=self.outline, tags="bg")
        self.tag_lower("bg")
        self.itemconfigure(self.win, width=max(w - 2 * self.pad, 1), height=max(h - 2 * self.pad, 1))

    def cap(self, text, fg=None, **pack):
        """Small uppercase mono caption, the portfolio's label style."""
        lbl = tk.Label(self.body, text=text.upper(), bg=self.fill, fg=fg or T["text2"], font=(MONO, 8))
        lbl.pack(**({"anchor": "w"} | pack))
        return lbl

    def label(self, text, size=10, fg=None, font=FONT, **pack):
        lbl = tk.Label(self.body, text=text, bg=self.fill, fg=fg or T["text"], font=(font, size))
        lbl.pack(**({"anchor": "w"} | pack))
        return lbl


class App:
    PAGES = ("Dashboard", "Calendar", "History", "Widget", "Settings")

    def __init__(self):
        self.cfg = DEFAULTS | (json.loads(CONFIG.read_text()) if CONFIG.exists() else {})
        self.cfg.setdefault("widget", dict(WIDGET_DEFAULT))
        ctypes.windll.winmm.timeBeginPeriod(1)  # 1 ms timers, or frame scheduling rounds to 15 ms steps
        self.sampler = Sampler(self.cfg, DB)
        self.sampler.start()
        self.worker = Worker(DB)
        self.worker.start()
        self.tracker = SessionTracker()
        self.con = connect(DB)  # this thread's own connection (Calendar and History)
        self.page = "Dashboard"
        self.compare_tab = "Gaming vs idle"
        self.settings_tab = "General"
        self.cal_month = date.today().replace(day=1)
        self.sel_day = date.today()
        self.hist_start = None
        self.hist_view = "Bills"
        self.app_range, self.app_day, self.app_sort, self.app_sel = "Day", date.today(), "Time", None
        self.sel_part = None
        self.dash = {"row": EMPTY, "today": EMPTY, "session": None, "extras": {}, "cycles": None, "trace": [],
                     "anom": None}
        self.detector = anomaly.Detector(MODEL_DIR)
        self.crash_since = None
        self.train_proc = None
        self.icons = {}

        self.root = tk.Tk()
        self.root.title("NeoN PC Monitor")
        try:
            self.root.iconbitmap(default=str(duck.write_ico(HERE / "duck.ico")))
        except tk.TclError:
            pass
        # Open centred on the main screen, not wherever Windows last put it.
        self.root.geometry(f"1480x960+{max((self.root.winfo_screenwidth() - 1480) // 2, 0)}+30")
        self.root.minsize(1320, 900)
        self.root.protocol("WM_DELETE_WINDOW", self.root.withdraw)  # close hides; it keeps recording, reopen from the Start Menu or the widget
        self.moved_at, self.win_pos = 0.0, None
        self.root.bind("<Configure>", self.on_move, add="+")
        self.root.bind("<Escape>", lambda e: self.pick_part(None) if self.sel_part else self.full_screen(False))
        self.root.bind("<F11>", lambda e: self.full_screen(not getattr(self, "fs", None)))
        self.root.bind("<KeyPress-r>", lambda e: self.page == "Dashboard" and hasattr(self, "scene")
                       and self.scene.edit and self.scene.rotate_selected())
        self.build_ui()

        self.widget = DesktopWidget(self.root, self.cfg, T, self.show, self.save_cfg,
                                    on_menu=lambda: (self.show(), self.select("Widget")), on_quit=self.quit)
        self.widget.apply()
        serve_screen()
        self.tick = 0
        self.last_frame = time.perf_counter()
        self.frame_ms = []
        self.show_evt = win32event.CreateEvent(None, False, False, SHOW_EVENT)
        self.refresh()
        self.frame()
        self.watch_show()

    def watch_show(self):
        """Launching the app again signals this event: open the window that is already running."""
        if win32event.WaitForSingleObject(self.show_evt, 0) == win32event.WAIT_OBJECT_0:
            self.show()
        self.root.after(300, self.watch_show)

    def save_cfg(self):
        CONFIG.write_text(json.dumps(self.cfg, indent=2))

    def dark_wanted(self):
        th = self.cfg.get("theme", "system")
        return windows_is_dark() if th == "system" else th == "dark"

    def cycle(self, at=None):
        return cycle_bounds(int(self.cfg["cycle_day"]), self.cfg["cycle_time"], at or datetime.now())

    def build_ui(self):
        self.dark = self.dark_wanted()
        set_theme(self.dark, self.cfg.get("accent"))
        self.grain_pil = grain_image(T["page"], T["grain"] if self.cfg.get("grain", True) else 0)
        self.grain = ImageTk.PhotoImage(self.grain_pil)
        self.icons = {}
        for w in self.root.winfo_children():
            if not isinstance(w, tk.Toplevel):
                w.destroy()
        self.root.configure(bg=T["side"])
        self.build_sidebar()
        self.main = tk.Frame(self.root, bg=T["page"])
        self.main.pack(side="left", fill="both", expand=True)
        self.pages = {}
        for name, build in (("Dashboard", self.build_dashboard), ("Calendar", self.build_calendar),
                            ("History", self.build_history), ("Widget", self.build_widget_page),
                            ("Settings", self.build_settings)):
            f = tk.Frame(self.main, bg=T["page"])
            tex = tk.Label(f, image=self.grain, bd=0)
            tex.place(x=0, y=0)
            build(f)
            tex.lower()
            self.pages[name] = f
        if hasattr(self, "widget"):
            self.widget.T = T
            self.widget.apply()
        page, self.page = self.page, None
        self.select(page)

    # ---- sidebar ----
    def build_sidebar(self):
        side = tk.Frame(self.root, bg=T["side"], width=216)
        side.pack(side="left", fill="y")
        side.pack_propagate(False)
        # NeoN's duck and name, as on the portfolio.
        logo = tk.Frame(side, bg=T["side"])
        logo.pack(anchor="w", padx=24, pady=(26, 0))
        cv = tk.Canvas(logo, width=40, height=44, bg=T["side"], highlightthickness=0)
        cv.pack(side="left")
        duck.draw_duck(cv, 1, 1, 2, body=T["side"], ink="#f3ece8", eye=T["red"])
        tk.Label(logo, text="NeoN", bg=T["side"], fg="#f3ece8", font=(DISPLAY, 28)).pack(side="left", padx=(10, 0))
        tk.Frame(side, bg=T["side_sel"], height=1).pack(fill="x", padx=26, pady=22)
        self.nav = {}
        for name in self.PAGES:
            row = tk.Frame(side, bg=T["side"], cursor="hand2")
            row.pack(fill="x", padx=(0, 16), pady=1)
            bar = tk.Frame(row, bg=T["side"], width=3)
            bar.pack(side="left", fill="y")
            icon = tk.Canvas(row, width=18, height=18, bg=T["side"], highlightthickness=0)
            icon.pack(side="left", padx=(24, 12), pady=11)
            lbl = tk.Label(row, text=name.upper(), bg=T["side"], fg=T["side_txt"], font=(MONO, 9))
            lbl.pack(side="left")
            for w in (row, icon, lbl):
                w.bind("<Button-1>", lambda e, n=name: self.select(n))
            self.nav[name] = (row, bar, icon, lbl)
        tk.Label(side, text="ESTIMATES FROM YOUR\nPART SPECS, NOT A\nWALL-METER READING.",
                 bg=T["side"], fg=T["side_txt"], font=(MONO, 7), justify="left").pack(side="bottom", anchor="w", padx=26, pady=24)

    def draw_icon(self, cv, name, color):
        cv.delete("all")
        if name == "Dashboard":
            for x, y in ((2, 2), (10, 2), (2, 10), (10, 10)):
                cv.create_rectangle(x, y, x + 6, y + 6, fill=color, outline="")
        elif name == "Calendar":
            cv.create_rectangle(2, 4, 16, 16, outline=color, width=2)
            cv.create_line(2, 8, 16, 8, fill=color, width=2)
            cv.create_line(6, 1, 6, 5, fill=color, width=2)
            cv.create_line(12, 1, 12, 5, fill=color, width=2)
        elif name == "History":
            for x, h in ((3, 6), (8, 11), (13, 8)):
                cv.create_rectangle(x, 16 - h, x + 3, 16, fill=color, outline="")
        elif name == "Widget":
            cv.create_rectangle(2, 3, 16, 15, outline=color, width=2)
            cv.create_rectangle(5, 6, 10, 9, fill=color, outline="")
            cv.create_line(5, 12, 13, 12, fill=color, width=2)
        else:
            cv.create_rectangle(4, 4, 14, 14, outline=color, width=2)
            for x0, y0, x1, y1 in ((9, 0, 9, 4), (9, 14, 9, 18), (0, 9, 4, 9), (14, 9, 18, 9)):
                cv.create_line(x0, y0, x1, y1, fill=color, width=2)

    def select(self, name):
        for n, (row, bar, icon, lbl) in self.nav.items():
            on = n == name
            bg = T["side_sel"] if on else T["side"]
            for w in (row, icon, lbl):
                w.configure(bg=bg)
            bar.configure(bg=T["red"] if on else T["side"])
            lbl.configure(fg="#f3ece8" if on else T["side_txt"])
            self.draw_icon(icon, n, T["red"] if on else T["side_txt"])
        if self.page:
            self.pages[self.page].pack_forget()
        self.page = name
        self.pages[name].pack(fill="both", expand=True, padx=28, pady=24)
        self.draw_current()

    # ---- helpers ----
    def sym(self):
        return "₱" if self.cfg["currency"].upper() == "PHP" else self.cfg["currency"] + " "

    def peso(self, kwh_):
        return f"{self.sym()}{cost(kwh_, self.cfg['rate_per_kwh']):,.2f}"

    def period(self, start, end):
        if isinstance(start, (date, datetime)):
            start, end = start.isoformat(), end.isoformat()
        return (totals(self.con, self.cfg["heavy_threshold"], start, end) or [EMPTY])[0]

    def chart(self, parent, h):
        fig = Figure(figsize=(6, h), dpi=96)
        cv = FigureCanvasTkAgg(fig, parent)
        cv.get_tk_widget().configure(bg=parent["bg"], highlightthickness=0)
        cv.get_tk_widget().pack(fill="both", expand=True, pady=(6, 0))
        return fig, cv

    def header(self, f, title, sub=""):
        h = tk.Frame(f, bg=T["page"])
        h.grid(row=0, column=0, columnspan=4, sticky="ew", pady=(0, 16))
        t = tk.Label(h, text=title, bg=T["page"], fg=T["text"], font=(DISPLAY, 26))
        t.pack(side="left")
        s = tk.Label(h, text=sub, bg=T["page"], fg=T["text2"], font=(MONO, 9))
        s.pack(side="left", padx=16, pady=(12, 0))
        return t, s, h

    def summary_card(self, f, rows, big=34):
        """One money figure in red, then supporting rows."""
        card = Card(f, pad=22)
        title_lbl = card.cap("")
        total = card.label("-", big, fg=T["red"], font=DISPLAY)
        out = {}
        for name in rows:
            r = tk.Frame(card.body, bg=T["card"])
            r.pack(fill="x", pady=(10, 0))
            tk.Label(r, text=PART_NAME.get(name, name).upper(), bg=T["card"], fg=T["text2"], font=(MONO, 8)).pack(side="left")
            v = tk.Label(r, text="-", bg=T["card"], fg=T["text"], font=(DISPLAY, 14))
            v.pack(side="right")
            out[name] = v
        return card, title_lbl, total, out

    def button(self, parent, text, cmd, primary=False):
        bg, fg, hov = (T["red"], WHITE, T["red_hi"]) if primary else (T["btn"], T["text"], T["btn_hover"])
        b = tk.Label(parent, text=text.upper(), bg=bg, fg=fg, font=(MONO, 8), padx=12, pady=6, cursor="hand2",
                     highlightthickness=1, highlightbackground=T["red"] if primary else T["line"])
        b.enabled = True
        b.bind("<Button-1>", lambda e: b.enabled and cmd())
        b.bind("<Enter>", lambda e: b.enabled and b.configure(bg=hov))
        b.bind("<Leave>", lambda e: b.configure(bg=bg))
        b.set_enabled = lambda on: (setattr(b, "enabled", on), b.configure(fg=fg if on else T["soft"],
                                                                             cursor="hand2" if on else ""))
        return b

    def tabs(self, parent, names, current, cmd):
        row = tk.Frame(parent, bg=T["card"])
        out = {}
        for name in names:
            b = tk.Label(row, text=name.upper(), font=(MONO, 8), padx=8, pady=4, cursor="hand2")
            b.pack(side="left", padx=(0, 2))
            b.bind("<Button-1>", lambda e, n=name: cmd(n))
            out[name] = b

        def paint(sel):
            for n, b in out.items():
                b.configure(bg=T["red"] if n == sel else T["card"], fg=WHITE if n == sel else T["text2"])
        paint(current)
        return row, paint

    # ---- Dashboard ----
    def visible_list(self, kind):
        names = TILES if kind == "tiles" else CARDS
        saved = [[k, on] for k, on in self.cfg["dashboard"].get(kind, []) if k in names]
        saved += [[k, True] for k in names if k not in {x for x, _ in saved}]  # anything new shows up
        return saved

    def build_dashboard(self, f):
        for c in range(4):
            f.columnconfigure(c, weight=1, uniform="d")
        f.rowconfigure(2, weight=5)
        f.rowconfigure(3, weight=3)
        self.greet, self.greet_sub, _ = self.header(f, "", "")

        tiles = [k for k, on in self.visible_list("tiles") if on]
        self.has = set(tiles)
        if tiles:
            row = tk.Frame(f, bg=T["page"])
            row.grid(row=1, column=0, columnspan=4, sticky="nsew")
            for i, key in enumerate(tiles):
                row.columnconfigure(i, weight=1, uniform="t")
                getattr(self, "tile_" + key)(row, i, i == len(tiles) - 1)

        cards = [k for k, on in self.visible_list("cards") if on]
        self.has |= set(cards)
        # Slots, filled in your order: big, tall on the right, then the bottom row.
        slots = {5: [(2, 0, 1, 3), (2, 3, 2, 1), (3, 0, 1, 1), (3, 1, 1, 1), (3, 2, 1, 1)],
                 4: [(2, 0, 1, 3), (2, 3, 2, 1), (3, 0, 1, 2), (3, 2, 1, 1)],
                 3: [(2, 0, 1, 3), (2, 3, 2, 1), (3, 0, 1, 3)],
                 2: [(2, 0, 2, 3), (2, 3, 2, 1)], 1: [(2, 0, 2, 4)], 0: []}[len(cards)]
        for key, (r, c, rs, cs) in zip(cards, slots):
            card = getattr(self, "card_" + key)(f)
            card.grid(row=r, column=c, rowspan=rs, columnspan=cs, sticky="nsew",
                      padx=(0, 0 if c + cs == 4 else 14), pady=(14, 0))

    def tile(self, f, col, title, last):
        c = Card(f)
        c.configure(height=128)
        c.grid(row=0, column=col, sticky="nsew", padx=(0, 0 if last else 14))
        c.cap(title)
        v = c.label("-", 30, font=DISPLAY)
        sub = c.label("", 8, fg=T["text2"], font=MONO)
        return v, sub

    def tile_money(self, f, col, last):
        # The one money figure on this page: the bill for the billing cycle you set.
        money = Card(f, fill=T["red"], outline=T["red"])
        money.configure(height=128)
        money.grid(row=0, column=col, sticky="nsew", padx=(0, 0 if last else 14))
        money.cap("Cycle cost so far", fg=T["on_red"])
        self.m_total = money.label("-", 34, fg=WHITE, font=DISPLAY)
        self.m_cycle = tk.Label(money.body, text="", bg=T["red"], fg=T["on_red"], font=(MONO, 8))
        self.m_cycle.pack(anchor="w")

    def tile_now(self, f, col, last):
        self.d_now, self.d_now_sub = self.tile(f, col, "Drawing now", last)

    def tile_energy(self, f, col, last):
        self.d_kwh, self.d_kwh_sub = self.tile(f, col, "Energy this cycle", last)

    def tile_session(self, f, col, last):
        self.d_sess, self.d_sess_sub = self.tile(f, col, "Current session", last)

    def tile_temps(self, f, col, last):
        c = Card(f)
        c.configure(height=128)
        c.grid(row=0, column=col, sticky="nsew", padx=(0, 0 if last else 14))
        c.cap("Temperatures")
        row = tk.Frame(c.body, bg=T["card"])
        row.pack(fill="x")
        self.temp_lbl, self.temp_sub = {}, {}
        for k in ("cpu", "gpu"):
            cell = tk.Frame(row, bg=T["card"])
            cell.pack(side="left", padx=(0, 26))
            v = tk.Label(cell, text="-", bg=T["card"], fg=T["text"], font=(DISPLAY, 30))
            v.pack(anchor="w")
            sub = tk.Label(cell, text=k.upper(), bg=T["card"], fg=T["text2"], font=(MONO, 8))
            sub.pack(anchor="w")
            self.temp_lbl[k], self.temp_sub[k] = v, sub

    def card_setup(self, f):
        wp = Card(f, pad=16)
        top = tk.Frame(wp.body, bg=T["card"])
        top.pack(fill="x")
        tk.Label(top, text="SETUP", bg=T["card"], fg=T["text"], font=(DISPLAY, 16)).pack(side="left")
        self.setup_hint = tk.Label(top, text="CLICK A PART · DRAG TO ROTATE · SCROLL TO ZOOM", bg=T["card"],
                                   fg=T["text2"], font=(MONO, 8))
        self.setup_hint.pack(side="left", padx=12, pady=(5, 0))
        self.scene_cv = tk.Canvas(wp.body, bg=T["page"], highlightthickness=1, highlightbackground=T["line"])
        self.scene_cv.pack(fill="both", expand=True, pady=(10, 0))
        self.scene = Scene(self.scene_cv, T, self.cfg, on_pick=self.pick_part, on_layout=self.save_cfg)
        self.scene.bg_src = self.grain_pil
        views, paint = self.tabs(top, ("2D", "3D"), "3D", lambda n: (self.scene.view(n), paint(n)))
        views.pack(side="right")
        self.edit_btn = self.button(top, "Edit layout", self.toggle_edit)
        self.edit_btn.pack(side="right", padx=(0, 10))
        self.fps_lbl = tk.Label(top, text="", bg=T["card"], fg=T["text2"], font=(MONO, 8))
        self.fps_lbl.pack(side="right", padx=(0, 10))

        # Detail panel for the part you clicked, floating over the scene's right side.
        d = self.detail = Card(self.scene_cv, pad=16)
        d.configure(width=262, height=300)
        self.det = {}
        self.det["cap"] = d.cap("")
        self.det["name"] = d.label("", 18, font=DISPLAY)
        self.det["watts"] = d.label("-", 32, font=DISPLAY)
        self.det["load"] = d.label("", 8, fg=T["text2"], font=MONO)
        self.det["spark"] = tk.Label(d.body, bg=T["card"], bd=0)
        self.det["spark"].pack(anchor="w", pady=(10, 2))
        d.cap("Last 15 minutes")
        self.det["cycle"] = d.label("", 8, font=MONO, pady=(10, 0))
        self.det["session"] = d.label("", 8, fg=T["text2"], font=MONO)
        self.button(d.body, "Reset view · Esc", lambda: self.pick_part(None)).pack(anchor="w", pady=(12, 0))

        # Layout editor bar, along the scene's bottom edge.
        e = self.editbar = tk.Frame(self.scene_cv, bg=T["card"], highlightthickness=1, highlightbackground=T["red"])
        tk.Label(e, text="EDITING · CLICK A THING, DRAG IT · R TURNS IT", bg=T["card"], fg=T["text"],
                 font=(MONO, 8)).pack(side="left", padx=10, pady=6)
        self.button(e, "Turn 90°", lambda: self.scene.rotate_selected()).pack(side="left", padx=4)
        tk.Label(e, text="SIZE", bg=T["card"], fg=T["text2"], font=(MONO, 8)).pack(side="left", padx=(10, 4))
        self.scale_var = tk.DoubleVar(value=1.0)
        tk.Scale(e, from_=0.5, to=1.8, resolution=0.05, orient="horizontal", variable=self.scale_var, length=120,
                 showvalue=False, bg=T["card"], troughcolor=T["track"], highlightthickness=0, bd=0,
                 activebackground=T["red"], command=self.set_scale).pack(side="left")
        self.button(e, "Reset layout", self.reset_layout).pack(side="left", padx=8)
        self.button(e, "Done", self.toggle_edit, primary=True).pack(side="left", padx=(0, 8))
        return wp

    def toggle_edit(self):
        sc = self.scene
        sc.edit = not sc.edit
        sc.sel = None
        if sc.edit:
            self.pick_part(None)
            self.editbar.place(relx=0, rely=1, x=10, y=-10, anchor="sw")
        else:
            self.editbar.place_forget()
            self.save_cfg()
        self.edit_btn.configure(text="EDITING" if sc.edit else "EDIT LAYOUT")

    def set_scale(self, v):
        sc = self.scene
        if sc.sel:
            sc.layout.setdefault(sc.sel, {"dx": 0, "dy": 0, "rot": 0, "scale": 1})["scale"] = float(v)

    def reset_layout(self):
        self.cfg["layout"] = {}
        self.save_cfg()

    def card_parts(self, f):
        pc = Card(f, pad=18)
        tk.Label(pc.body, text="PARTS", bg=T["card"], fg=T["text"], font=(DISPLAY, 16)).pack(anchor="w")
        pc.cap("Live draw · click one to zoom in")
        cv, inner = scrollable(pc.body, T["card"])
        cv.pack(fill="both", expand=True)
        self.build_parts(inner)
        return pc

    def card_trace(self, f):
        tr = Card(f, pad=18)
        tr.cap("Power · last 15 minutes")
        cv = tk.Canvas(tr.body, bg=T["card"], highlightthickness=0)
        cv.pack(fill="both", expand=True, pady=(6, 0))
        self.chart_live = LiveChart(cv, T)
        return tr

    def card_anomalies(self, f):
        c = Card(f, pad=18)
        top = tk.Frame(c.body, bg=T["card"])
        top.pack(fill="x")
        tk.Label(top, text="ANOMALIES", bg=T["card"], fg=T["text"], font=(DISPLAY, 16)).pack(side="left")
        self.anom_btn = self.button(top, "Train now", self.train_now)
        self.anom_btn.pack(side="right")
        self.anom_status = c.cap("")
        self.anom_status.configure(justify="left")
        self.anom_status.bind("<Configure>", lambda e: e.widget.configure(wraplength=max(e.width, 120)))
        self.anom_list = tk.Frame(c.body, bg=T["card"])
        self.anom_list.pack(fill="both", expand=True, pady=(8, 0))
        self.paint_anomalies()
        return c

    def paint_anomalies(self):
        res = self.dash.get("anom")
        if res is None or "anomalies" not in self.has or not hasattr(self, "anom_list"):
            return
        st, meta, days = res["status"], res["meta"], res["days"]
        if st.get("state") == "training" and res["training"]:
            text = f"Training · {st.get('step', '')}"
        elif st.get("state") == "error":
            text = f"Training failed · {st.get('step', '')[:60]}"
        elif meta:
            trained = datetime.fromisoformat(meta["trained_at"])
            text = f"Model trained {trained:%b %d} · next {trained + timedelta(days=anomaly.RETRAIN_DAYS):%b %d}"
        else:
            left = max(1, int(np.ceil(anomaly.MIN_DAYS - days)))
            text = f"Learning · {left} day{'s' if left > 1 else ''} left"
        self.anom_status.configure(text=text.upper())
        self.anom_btn.set_enabled(days >= anomaly.MIN_DAYS and not res["training"])
        for w in self.anom_list.winfo_children():
            w.destroy()
        if not res["recent"]:
            tk.Label(self.anom_list, text="Nothing unusual found.", bg=T["card"], fg=T["text2"],
                     font=(FONT, 10)).pack(anchor="w")
        room = self.anom_list.winfo_height()
        for ts, _, kind, _, detail in res["recent"][:5]:
            row = self.anomaly_row(self.anom_list, ts, kind, detail, wrap=self.anom_list.winfo_width() - 20)
            self.anom_list.update_idletasks()
            if room > 1 and self.anom_list.winfo_reqheight() > room:  # only whole rows: drop the one that doesn't fit
                row.destroy()
                break

    def anomaly_row(self, parent, ts, kind, detail, wrap=280, day=False):
        row = tk.Frame(parent, bg=T["card"])
        row.pack(fill="x", pady=(0, 8))
        tk.Frame(row, bg=T["red"] if kind in ("crash", "point") else T["ink"], width=3).pack(side="left", fill="y",
                                                                                          padx=(0, 9))
        body = tk.Frame(row, bg=T["card"])
        body.pack(side="left", fill="x", expand=True)
        when = datetime.fromisoformat(ts).strftime("%H:%M" if day else "%b %d · %H:%M")
        tk.Label(body, text=f"{when} · {kind}".upper(), bg=T["card"], fg=T["red"] if kind == "crash" else T["text2"],
                 font=(MONO, 8)).pack(anchor="w")
        tk.Label(body, text=detail, bg=T["card"], fg=T["text"], font=(FONT, 9), justify="left",
                 wraplength=max(wrap, 180)).pack(anchor="w")
        return row

    def train_now(self):
        """Train in a separate, low-priority process; the app keeps running and picks up the model when done."""
        if self.train_proc and self.train_proc.poll() is None:
            return
        import shutil
        import subprocess
        # The exe has no TensorFlow (it would add ~2 GB): training runs the source with your installed Python.
        src = HERE.parent / "app.py" if FROZEN else HERE / "app.py"
        py = (shutil.which("pythonw") or shutil.which("python")) if FROZEN else sys.executable
        if not py or not src.exists():
            anomaly.status(MODEL_DIR, state="error", step="Training needs Python with TensorFlow and the source folder")
            return
        args = [py, str(src), "--train", "--db", str(DB), "--model", str(MODEL_DIR)]  # the exact files this app uses
        MODEL_DIR.mkdir(exist_ok=True)
        anomaly.status(MODEL_DIR, state="training", step="starting")
        self.train_proc = subprocess.Popen(args, cwd=HERE, creationflags=0x00004000 | 0x08000000)  # below normal, no window
        self.worker.ask("anom", self.job_anom, self.got_anom)

    def job_anom(self, con):
        """Worker thread, every minute: new crashes, score new readings, and what the card shows."""
        since = self.crash_since or datetime.now() - timedelta(days=60)
        self.crash_since = datetime.now() - timedelta(minutes=10)
        try:
            anomaly.save_crashes(con, anomaly.crash_times(since))
        except Exception as e:  # no access to the event log: only crash flags are lost
            print("crash check:", repr(e))
        anomaly.score_new(con, self.detector)
        st = anomaly.read_status(MODEL_DIR)
        fresh = st.get("at") and datetime.now() - datetime.fromisoformat(st["at"]) < timedelta(minutes=30)
        running = bool(self.train_proc and self.train_proc.poll() is None) or (st.get("state") == "training" and fresh)
        return dict(status=st, meta=self.detector.meta, days=anomaly.history_days(con), training=running,
                    recent=anomaly.recent(con, 10))

    def got_anom(self, res):
        self.dash["anom"] = res
        meta = res["meta"]
        stale = not meta or datetime.now() - datetime.fromisoformat(meta["trained_at"]) > timedelta(days=anomaly.RETRAIN_DAYS)
        if res["days"] >= anomaly.MIN_DAYS and stale and not res["training"] and res["status"].get("state") != "error":
            self.train_now()  # first model, or the weekly retrain
        if self.page == "Dashboard":
            self.paint_anomalies()

    def card_compare(self, f):
        cmp_ = Card(f, pad=18)
        self.cmp_pages = {n: tk.Frame(cmp_.body, bg=T["card"]) for n in ("Gaming vs idle", "Cycles")}
        tabs, self.cmp_paint = self.tabs(cmp_.body, self.cmp_pages, self.compare_tab, self.show_compare)
        tabs.pack(anchor="w")
        self.build_gaming(self.cmp_pages["Gaming vs idle"])
        self.cycles_fig, self.cycles_cv = self.chart(self.cmp_pages["Cycles"], 1.8)
        self.show_compare(self.compare_tab)
        return cmp_

    def show_compare(self, name):
        self.compare_tab = name
        self.cmp_paint(name)
        for page in self.cmp_pages.values():
            page.pack_forget()
        self.cmp_pages[name].pack(fill="both", expand=True, pady=(8, 0))
        if name == "Cycles":
            self.worker.ask("cycles", self.job_cycles, self.got_cycles)  # fetch now, not at the next slow tick
            self.draw_cycles()
        else:
            self.draw_gaming()

    def part_list(self):
        """Built-in parts, then your own: (key, title, colour)."""
        out = [(p, PART_NAME[p], PART_INK[p]) for p in PARTS]
        inks = (T["red_hi"], T["text2"], T["soft"], T["tint"])
        for i, x in enumerate(p for p in self.cfg.get("extra_parts", [])
                              if not p.get("hidden") and p.get("when") != "none"):  # no power: 3D only
            out.append(("x:" + x["id"], x["name"], inks[i % len(inks)]))
        return out

    def build_parts(self, f):
        self.part_rows = {}
        plist = self.part_list()
        compact = len(plist) > 5
        for p, title, ink in plist:
            box = tk.Frame(f, bg=T["card"], cursor="hand2")
            box.pack(fill="x", pady=(6 if compact else 12, 0))
            tk.Frame(box, bg=T["line"], height=1).pack(fill="x", pady=(0, 6 if compact else 10))
            inner = tk.Frame(box, bg=T["card"])
            inner.pack(fill="x")
            mark = tk.Frame(inner, bg=T["card"], width=3)
            mark.pack(side="left", fill="y", padx=(0, 8))
            body = tk.Frame(inner, bg=T["card"])
            body.pack(side="left", fill="x", expand=True)
            top = tk.Frame(body, bg=T["card"])
            top.pack(fill="x")
            sw = tk.Canvas(top, width=10, height=10, bg=T["card"], highlightthickness=0)
            sw.create_rectangle(0, 0, 10, 10, fill=ink, outline=T["line"])
            sw.pack(side="left", padx=(0, 8))
            tk.Label(top, text=title.upper(), bg=T["card"], fg=T["text"], font=(DISPLAY, 12 if compact else 13)).pack(side="left")
            live = tk.Label(top, text="-", bg=T["card"], fg=T["text"], font=(DISPLAY, 15 if compact else 18))
            live.pack(side="right")
            sub = tk.Label(body, text="", bg=T["card"], fg=T["text2"], font=(MONO, 8))
            if not compact:
                sub.pack(anchor="w", pady=(2, 6))
            bar = tk.Canvas(body, height=5, bg=T["card"], highlightthickness=0)
            bar.pack(fill="x", pady=(3, 0) if compact else 0)
            cyc = tk.Label(body, text="", bg=T["card"], fg=T["text2"], font=(MONO, 8))
            cyc.pack(anchor="w", pady=(4 if compact else 6, 0))

            def bind_all(w, p=p):
                w.bind("<Button-1>", lambda e: self.pick_part(p))
                for ch in w.winfo_children():
                    bind_all(ch, p)
            bind_all(box)
            self.part_rows[p] = dict(live=live, sub=sub, bar=bar, cyc=cyc, mark=mark, ink=ink, shown=0.0, target=0.0,
                                     drawn=-1.0)

    def pick_part(self, tag):
        """Click a part (card or 3D): fly the camera to it and open its detail panel; again to go back."""
        if not hasattr(self, "scene") or "setup" not in self.has:
            return
        if tag is None or tag == self.sel_part:
            tag = None
        if self.scene.focus != tag:
            self.scene.focus_on(tag)
        self.sel_part = tag
        for p, row in getattr(self, "part_rows", {}).items():
            row["mark"].configure(bg=T["red"] if p == tag else T["card"])
        if tag:
            self.detail.place(relx=1, x=-12, y=12, anchor="ne")
            self.fill_detail()
        else:
            self.detail.place_forget()

    def part_title(self, p):
        if p == "mains":
            return "Wall outlet", "Everything together"
        if p.startswith("x:"):
            x = next((x for x in self.cfg.get("extra_parts", []) if "x:" + x["id"] == p), None)
            return (x["name"], WHEN.get(x.get("when", "pc"), "")) if x else (p, "")
        c = self.cfg
        return PART_NAME[p], {"cpu": c["cpu_name"], "gpu": c["gpu_name"], "monitor": c["monitor_name"],
                              "base": "Motherboard, RAM, drives, fans",
                              "psu_loss": f"{c['psu_efficiency']:.0%} efficient PSU"}[p]

    def fill_detail(self):
        p = self.sel_part
        if not p:
            return
        s, D = self.sampler.latest, self.det
        title, model = self.part_title(p)
        D["cap"].configure(text=model.upper())
        D["name"].configure(text=title.upper())
        w = s["watts"] if p == "mains" else s["parts"].get(p, 0)
        D["watts"].configure(text=f"{w:.0f} W", fg=T["red"] if p in self.hot() else T["text"])
        info = {"cpu": f"LOAD {s['cpu']:.0f}%" + (f" · {s['cpu_temp']:.0f}°C" if s.get("cpu_temp") is not None else ""),
                "gpu": f"LOAD {s['gpu']:.0f}%" + (f" · {s['gpu_temp']:.0f}°C" if s.get("gpu_temp") is not None else "")
                       + (f" · HOTSPOT {s['gpu_hotspot']:.0f}°C" if s.get("gpu_hotspot") is not None else ""),
                "monitor": "SCREENS ON" if s["screen_on"] else "SCREENS OFF"}.get(p, "")
        D["load"].configure(text=info)
        # Its own last 15 minutes, from the trace rows.
        rows = self.dash["trace"]
        col = {"mains": 1, "cpu": 4, "gpu": 5, "base": 6, "monitor": 7, "psu_loss": 8}.get(p)
        if col is not None:
            vals = [r[col] for r in rows]
        else:
            vals = [json.loads(r[9]).get(p, 0) if r[9] else 0 for r in rows]
        self.det_photo = ImageTk.PhotoImage(spark(228, 48, vals, T["red"], T["card"]))
        D["spark"].configure(image=self.det_photo)
        row = self.dash["row"]
        if p == "mains":
            k = row[4]
        elif p.startswith("x:"):
            k = self.dash["extras"].get(p, 0)
        else:
            k = row[5 + PARTS.index(p)]
        share = k / row[4] if row[4] else 0
        D["cycle"].configure(text=f"THIS CYCLE {k:.2f} kWh · {share:.0%} OF ALL")
        ss = self.dash["session"]
        if ss and p in PARTS:
            D["session"].configure(text=f"THIS SESSION {ss['parts'][PARTS.index(p)]:.3f} kWh")
        elif ss and p == "mains":
            D["session"].configure(text=f"THIS SESSION {ss['kwh']:.3f} kWh")
        else:
            D["session"].configure(text="")

    def part_subtitle(self, p, s):
        c = self.cfg
        temp = lambda k: f" · {s[k]:.0f}°C" if s.get(k) is not None else ""
        if p.startswith("x:"):
            x = next((x for x in c.get("extra_parts", []) if "x:" + x["id"] == p), {})
            return WHEN.get(x.get("when", "pc"), "")
        return {"cpu": f"{c['cpu_name']} · load {s['cpu']:.0f}%{temp('cpu_temp')}",
                "gpu": f"{c['gpu_name']} · load {s['gpu']:.0f}%{temp('gpu_temp')}",
                "base": "Motherboard, RAM, drives, fans",
                "monitor": f"{c['monitor_name']} · {'on' if s['screen_on'] else 'off'}",
                "psu_loss": f"Heat in a {c['psu_efficiency']:.0%} efficient PSU"}[p]

    def build_gaming(self, f):
        self.g_split = tk.Canvas(f, height=10, bg=T["card"], highlightthickness=0)
        self.g_split.pack(fill="x", pady=(4, 8))
        self.g_frac = [0.0, 0.0]
        self.g_cells = {}
        for key, title, color in (("heavy", "Gaming / heavy", T["red"]), ("normal", "Normal / idle", T["ink"])):
            row = tk.Frame(f, bg=T["card"])
            row.pack(fill="x", pady=(4, 0))
            dot = tk.Canvas(row, width=8, height=8, bg=T["card"], highlightthickness=0)
            dot.create_rectangle(0, 0, 8, 8, fill=color, outline="")
            dot.pack(side="left", padx=(0, 6))
            tk.Label(row, text=title.upper(), bg=T["card"], fg=T["text2"], font=(MONO, 8)).pack(side="left")
            kwh = tk.Label(row, text="-", bg=T["card"], fg=T["text"], font=(DISPLAY, 14))
            kwh.pack(side="right")
            sub = tk.Label(f, text="", bg=T["card"], fg=T["text2"], font=(MONO, 8))
            sub.pack(anchor="w")
            self.g_cells[key] = (kwh, sub)
        self.g_note = tk.Label(f, text="", bg=T["card"], fg=T["text"], font=(FONT, 9), wraplength=260, justify="left")
        self.g_note.pack(anchor="w", pady=(8, 0))

    def draw_gaming(self):
        row = self.dash["row"]
        hk, hs = row[HEAVY_KWH], row[3]
        nk, ns = row[4] - hk, row[1] - hs
        total = row[4] or 1
        self.g_frac[1] = hk / total
        for key, k, s in (("heavy", hk, hs), ("normal", nk, ns)):
            kwh, sub = self.g_cells[key]
            kwh.configure(text=f"{k:.2f} kWh")
            sub.configure(text=f"{hm(s)} · AVG {k * 3_600_000 / s:.0f} W" if s else "-")
        if hs and ns:
            ratio = (hk / hs) / (nk / ns)
            self.g_note.configure(text=f"Gaming draws {ratio:.1f}x the power per hour: {hs / row[1]:.0%} of the "
                                       f"time, {hk / total:.0%} of the energy this cycle.")
        else:
            self.g_note.configure(text="Not enough heavy-load time this cycle to compare yet.")

    def paint_split(self, dt):
        cv = self.g_split
        old = self.g_frac[0]
        self.g_frac[0] = ease_dt(old, self.g_frac[1], dt)
        if abs(old - self.g_frac[0]) < 1e-4 and cv.find_all():
            return
        w = cv.winfo_width()
        cv.delete("all")
        cv.create_rectangle(0, 0, w, 10, fill=T["ink"], outline="")
        cv.create_rectangle(0, 0, w * self.g_frac[0], 10, fill=T["red"], outline="")

    def past_cycles(self, start, n=12):
        """The n billing cycles ending with the one that starts at `start`, oldest first."""
        out = [self.cycle(start)]
        while len(out) < n:
            out.insert(0, self.cycle(out[0][0] - timedelta(seconds=1)))
        return out

    def draw_cycles(self):
        """Every cycle as a bar, in kWh (the dashboard keeps money to the one figure)."""
        if self.dash["cycles"] is None:
            return
        cycles, vals = self.dash["cycles"]
        ax = self.cycles_fig.gca()
        ax.clear()
        bars = ax.bar(range(12), vals, color=[T["red"] if i == 11 else T["ink"] for i in range(12)], width=0.6)
        ax.bar_label(bars, labels=[f"{v:.0f}" if v else "" for v in vals], padding=2, fontsize=7, color=T["text2"])
        ax.set_xticks(range(12), [s.strftime("%b")[:1] for s, _ in cycles], fontsize=7)
        ax.set_ylim(0, max(vals + [1]) * 1.25)
        ax.set_yticks([])
        ax.grid(False)
        ax.set_title("kWh per billing cycle", loc="left", fontsize=8, color=T["text2"])
        self.cycles_fig.tight_layout(pad=0.4)
        self.cycles_cv.draw_idle()

    # Data for the dashboard is read on the worker thread; these run there.
    def job_fast(self, con):
        th = self.cfg["heavy_threshold"]
        today = date.today()
        since = (datetime.now() - timedelta(minutes=16)).isoformat(timespec="seconds")
        trace = con.execute("SELECT ts, watts, cpu, gpu, cpu_w, gpu_w, base_w, monitor_w, psu_loss_w, extra "
                            "FROM samples WHERE ts >= ? ORDER BY ts", (since,)).fetchall()
        return dict(today=(totals(con, th, today.isoformat(), (today + timedelta(days=1)).isoformat()) or [EMPTY])[0],
                    session=self.tracker.update(con, th), trace=trace)

    def job_slow(self, con):
        th = self.cfg["heavy_threshold"]
        start, end = self.cycle()
        out = dict(row=(totals(con, th, start.isoformat(), end.isoformat()) or [EMPTY])[0], cycle=(start, end),
                   extras=extra_totals(con, start.isoformat(), end.isoformat()))
        if self.compare_tab == "Cycles":
            out["cycles"] = self.job_cycles(con)
        return out

    def job_cycles(self, con):
        th = self.cfg["heavy_threshold"]
        cycles = self.past_cycles(self.cycle()[0])
        return cycles, [(totals(con, th, s.isoformat(), e.isoformat()) or [EMPTY])[0][4] for s, e in cycles]

    def got_cycles(self, res):
        self.dash["cycles"] = res
        if self.page == "Dashboard" and self.compare_tab == "Cycles":
            self.draw_cycles()

    def got_fast(self, res):
        self.dash.update(res)
        self.apply_trace()
        if self.page == "Dashboard":
            self.draw_dashboard_fast()

    def got_slow(self, res):
        self.dash.update(res)
        if self.page == "Dashboard":
            self.draw_dashboard_slow()

    def draw_dashboard_fast(self):
        s = self.dash["session"]
        if "session" in self.has:
            self.d_sess.configure(text=hm(s["secs"]) if s else "-")
            self.d_sess_sub.configure(text=f"SINCE {s['start']:%H:%M} · {s['kwh']:.2f} kWh" if s else "")
        if self.sel_part:
            self.fill_detail()

    def draw_dashboard_slow(self):
        row = self.dash["row"]
        start, end = self.dash.get("cycle") or self.cycle()
        hour = datetime.now().hour
        part = "morning" if hour < 12 else "afternoon" if hour < 18 else "evening"
        self.greet.configure(text=f"GOOD {part.upper()}, {getpass.getuser().upper()}")
        self.greet_sub.configure(text=datetime.now().strftime("%A %d %B %Y").upper())
        if "money" in self.has:
            self.m_total.configure(text=self.peso(row[4]))
            self.m_cycle.configure(text=f"{start:%b %d %H:%M} → {end:%b %d %H:%M}".upper())
        if "energy" in self.has:
            self.d_kwh.configure(text=f"{row[4]:.2f} kWh")
            self.d_kwh_sub.configure(text=f"{hm(row[1])} ON · {hm(row[3])} HEAVY")
        if "parts" in self.has:
            for p, row_w in self.part_rows.items():
                k = self.dash["extras"].get(p, 0) if p.startswith("x:") else row[5 + PARTS.index(p)]
                share = k / row[4] if row[4] else 0
                row_w["cyc"].configure(text=f"CYCLE {k:.2f} kWh · {share:.0%} OF TOTAL")
        if "compare" in self.has:
            if self.compare_tab == "Gaming vs idle":
                self.draw_gaming()
            else:
                self.draw_cycles()

    # ---- live chart: data every 2 s, motion every frame ----
    def apply_trace(self):
        rows = self.dash["trace"]
        if not rows or not hasattr(self, "chart_live"):
            return
        t = np.array([datetime.fromisoformat(r[0]).timestamp() for r in rows])
        w = np.array([r[1] for r in rows], float)
        sx, sy = smooth(t, w)
        th = self.cfg["heavy_threshold"]
        spans, start = [], None
        for r, ts in zip(rows, t):  # heavy-load stretches
            if max(r[2], r[3]) >= th and start is None:
                start = ts
            elif max(r[2], r[3]) < th and start is not None:
                spans.append((start, ts))
                start = None
        if start is not None:
            spans.append((start, t[-1]))
        self.chart_live.set_data(sx, sy, t, w, spans)

    # ---- Calendar: every day, every session ----
    def build_calendar(self, f):
        f.columnconfigure(0, weight=3, uniform="c")
        f.columnconfigure(1, weight=2, uniform="c")
        f.rowconfigure(1, weight=1)
        _, _, h = self.header(f, "CALENDAR", "EVERY SESSION, POWER-ON TO SHUTDOWN")
        self.button(h, "Next ›", lambda: self.cal_shift(1)).pack(side="right")
        self.cal_lbl = tk.Label(h, text="", bg=T["page"], fg=T["text"], font=(DISPLAY, 16), width=15)
        self.cal_lbl.pack(side="right")
        self.button(h, "‹ Prev", lambda: self.cal_shift(-1)).pack(side="right")
        self.button(h, "Today", self.cal_today).pack(side="right", padx=(0, 10))

        cal = Card(f, pad=16)
        cal.grid(row=1, column=0, sticky="nsew", padx=(0, 14))
        self.cal_cv = tk.Canvas(cal.body, bg=T["card"], highlightthickness=0)
        self.cal_cv.pack(fill="both", expand=True)
        self.cal_cv.bind("<Button-1>", self.cal_click)
        self.cal_cv.bind("<Configure>", lambda e: self.paint_calendar())
        self.cal_data = ({}, {}, {})

        d = Card(f, pad=20)
        d.grid(row=1, column=1, sticky="nsew")
        self.day_title = d.label("", 22, font=DISPLAY)
        self.day_sub = d.cap("")
        stats = tk.Frame(d.body, bg=T["card"])
        stats.pack(fill="x", pady=(12, 0))
        self.day_stats = {}
        for i, k in enumerate(("Cost", "Energy", "PC on", "Sessions")):
            stats.columnconfigure(i, weight=1)
            tk.Label(stats, text=k.upper(), bg=T["card"], fg=T["text2"], font=(MONO, 8)).grid(row=0, column=i, sticky="w")
            v = tk.Label(stats, text="-", bg=T["card"], fg=T["red"] if k == "Cost" else T["text"], font=(DISPLAY, 18))
            v.grid(row=1, column=i, sticky="w")
            self.day_stats[k] = v
        self.day_apps = d.cap("", fg=T["text"], pady=(10, 0))
        self.dayfig, self.daycv = self.chart(d.body, 1.7)
        d.cap("Sessions", pady=(10, 4))
        # A list that scrolls with the mouse wheel.
        holder = tk.Canvas(d.body, bg=T["card"], highlightthickness=0)
        holder.pack(fill="both", expand=True)
        self.sess_list = tk.Frame(holder, bg=T["card"])
        win = holder.create_window(0, 0, window=self.sess_list, anchor="nw")
        holder.bind("<Configure>", lambda e: holder.itemconfigure(win, width=e.width))
        self.sess_list.bind("<Configure>", lambda e: holder.configure(scrollregion=holder.bbox("all")))
        wheel = lambda e: holder.yview_scroll(-e.delta // 120, "units")
        holder.bind("<Enter>", lambda e: holder.bind_all("<MouseWheel>", wheel))
        holder.bind("<Leave>", lambda e: holder.unbind_all("<MouseWheel>"))

    def cal_shift(self, n):
        y, m = divmod(self.cal_month.month - 1 + n, 12)
        self.cal_month = date(self.cal_month.year + y, m + 1, 1)
        self.draw_calendar()

    def cal_today(self):
        self.cal_month, self.sel_day = date.today().replace(day=1), date.today()
        self.draw_calendar()

    def cal_first(self):
        return self.cal_month - timedelta(days=(self.cal_month.weekday() + 1) % 7)  # weeks start on Sunday

    def draw_calendar(self):
        self.ask_month()
        self.cal_lbl.configure(text=self.cal_month.strftime("%B %Y").upper())
        self.paint_calendar()
        self.draw_day()

    def ask_month(self):
        first = self.cal_first()
        start, end = first.isoformat(), (first + timedelta(days=42)).isoformat()
        self.worker.ask("month", lambda con: (first, (
            {r[0]: r for r in totals(con, self.cfg["heavy_threshold"], start, end, keylen=10)},
            session_starts(con, start, end), anomaly.per_key(con, start, end, 10))), self.got_month)

    def got_month(self, res):
        first, self.cal_data = res
        if first != self.cal_first():  # you moved on to another month while this one loaded
            self.ask_month()
        self.paint_calendar()

    def paint_calendar(self):
        cv = self.cal_cv
        w, h = cv.winfo_width(), cv.winfo_height()
        if w < 50:
            return
        daily, starts, flags = self.cal_data
        first = self.cal_first()
        cv.delete("all")
        head = 24
        cw, ch = w / 7, (h - head) / 6
        self.cal_geo = (cw, ch, head, first)
        for i, d in enumerate(("SUN", "MON", "TUE", "WED", "THU", "FRI", "SAT")):
            cv.create_text(i * cw + 6, 10, text=d, anchor="w", fill=T["text2"], font=(MONO, 8))
        kmax = max((r[4] for r in daily.values()), default=0) or 1
        rate = self.cfg["rate_per_kwh"]
        for n in range(42):
            d = first + timedelta(days=n)
            x0, y0 = (n % 7) * cw, head + (n // 7) * ch
            x1, y1 = x0 + cw - 4, y0 + ch - 4
            r = daily.get(d.isoformat())
            k = r[4] if r else 0
            inside = d.month == self.cal_month.month
            fill = mix(T["card"], T["red"], 0.08 + 0.4 * k / kmax) if k else T["track"] if inside else T["card"]
            cv.create_polygon(x0, y0, x1, y0, x1, y1 - 8, x1 - 8, y1, x0, y1, fill=fill,
                              outline=T["red"] if d == self.sel_day else T["ink"] if d == date.today() else "",
                              width=2)
            fg = T["text"] if inside else T["soft"]
            cv.create_text(x0 + 8, y0 + 12, text=f"{d.day:02d}", anchor="w", fill=fg, font=(MONO, 9))
            if self.cycle(datetime.combine(d, datetime.max.time()))[0].date() == d:  # a billing cycle starts today
                cv.create_polygon(x1 - 16, y0, x1, y0, x1, y0 + 16, fill=T["red"], outline="")
                cv.create_text(x1 - 20, y0 + 9, text="CYCLE", anchor="e", fill=T["red"], font=(MONO, 7))
            if k:
                cv.create_text(x0 + 8, y1 - 28, text=f"{self.sym()}{k * rate:,.2f}", anchor="w", fill=fg,
                               font=(DISPLAY, 15))
                cv.create_text(x0 + 8, y1 - 11, text=f"{k:.2f} kWh · {hm(r[1])}", anchor="w", fill=fg, font=(MONO, 7))
            if flags.get(d.isoformat()):  # anomalies that day
                cv.create_rectangle(x1 - 14, y0 + 24, x1 - 8, y0 + 30, fill=T["red"], outline="")
                cv.create_text(x1 - 18, y0 + 27, text=str(flags[d.isoformat()]), anchor="e", fill=T["red"],
                               font=(MONO, 8))
            for j in range(min(starts.get(d.isoformat(), 0), 6)):  # one tick per session
                cv.create_rectangle(x0 + 8 + j * 7, y0 + 24, x0 + 13 + j * 7, y0 + 29, fill=fg, outline="")

    def cal_click(self, e):
        cw, ch, head, first = self.cal_geo
        if e.y < head:
            return
        n = int(e.x // cw) + 7 * int((e.y - head) // ch)
        self.sel_day = first + timedelta(days=min(max(n, 0), 41))
        if self.sel_day.month != self.cal_month.month:
            self.cal_month = self.sel_day.replace(day=1)
            self.draw_calendar()
        else:
            self.paint_calendar()
            self.draw_day()

    def draw_day(self):
        d0 = self.sel_day
        d1 = d0 + timedelta(days=1)
        midnight = datetime.combine(d0, datetime.min.time())
        row = self.period(d0, d1)
        ss = [s for s in sessions(self.con, (d0 - timedelta(days=1)).isoformat(), d1.isoformat(),
                                  self.cfg["heavy_threshold"]) if s["start"].date() == d0]
        self.day_title.configure(text=d0.strftime("%A %d %B").upper())
        ago = (date.today() - d0).days
        self.day_sub.configure(text="TODAY" if ago == 0 else f"{ago} DAYS AGO" if ago > 0 else "UPCOMING")
        for k, v in {"Cost": self.peso(row[4]), "Energy": f"{row[4]:.2f} kWh", "PC on": hm(row[1]),
                     "Sessions": str(len(ss))}.items():
            self.day_stats[k].configure(text=v)
        top = app_totals(self.con, d0.isoformat(), d1.isoformat(), order="time", limit=3)
        self.day_apps.configure(text="TOP APPS  " + "  ·  ".join(f"{(t or a)[:18].upper()} {hm(sec)}"
                                                                  for a, t, _, sec, *_ in top if sec) if top else "")

        # The day's power, with each session shaded and numbered.
        pts = self.con.execute("SELECT ts, watts FROM samples WHERE ts >= ? AND ts < ? ORDER BY ts",
                               (d0.isoformat(), d1.isoformat())).fetchall()
        ax = self.dayfig.gca()
        ax.clear()
        if pts:
            t = np.array([(datetime.fromisoformat(ts) - midnight).total_seconds() / 3600 for ts, _ in pts])
            wv = np.array([p[1] for p in pts], float)
            gaps = np.where(np.diff(t) > 300 / 3600)[0] + 1  # break the line where the PC was off
            t, wv = np.insert(t, gaps, np.nan), np.insert(wv, gaps, np.nan)
            ax.fill_between(t, wv, color=T["red"], alpha=T["fill_alpha"] * 0.6, lw=0)
            ax.plot(t, wv, color=T["red"], lw=1)
            ax.set_ylim(0, np.nanmax(wv) * 1.3)
        for i, s in enumerate(ss, 1):
            a = (s["start"] - midnight).total_seconds() / 3600
            b = min((s["end"] - midnight).total_seconds() / 3600, 24)
            ax.axvspan(a, b, color=T["ink"], alpha=0.06, lw=0)
            ax.text(a, 0.97, f" #{i}", transform=ax.get_xaxis_transform(), va="top", fontsize=7, color=T["text2"])
        flagged = self.con.execute("SELECT ts, end_ts, kind, score, detail FROM anomalies WHERE ts >= ? AND ts < ? "
                                   "ORDER BY ts", (d0.isoformat(), d1.isoformat())).fetchall()
        for ts, *_ in flagged:
            ax.axvline((datetime.fromisoformat(ts) - midnight).total_seconds() / 3600, color=T["red"], lw=1, ls="--")
        ax.set_xlim(0, 24)
        ax.set_xticks(range(0, 25, 3), [f"{h:02d}" for h in range(0, 25, 3)])
        ax.yaxis.set_major_formatter(lambda v, _: f"{v:.0f} W")
        self.dayfig.subplots_adjust(left=0.13, right=0.99, top=0.95, bottom=0.14)
        self.daycv.draw_idle()

        for w in self.sess_list.winfo_children():
            w.destroy()
        for ts, _, kind, _, detail in flagged:
            self.anomaly_row(self.sess_list, ts, kind, detail, wrap=360, day=True)
        if not ss:
            tk.Label(self.sess_list, text="No sessions recorded on this day.", bg=T["card"], fg=T["text2"],
                     font=(FONT, 10)).pack(anchor="w")
        rate = self.cfg["rate_per_kwh"]
        for i, s in enumerate(ss, 1):
            live = (datetime.now() - s["end"]).total_seconds() < 300
            row = tk.Frame(self.sess_list, bg=T["card"])
            row.pack(fill="x", pady=(0, 10))
            tk.Frame(row, bg=T["red"] if live else T["line"], width=3).pack(side="left", fill="y", padx=(0, 10))
            body = tk.Frame(row, bg=T["card"])
            body.pack(side="left", fill="x", expand=True)
            top = tk.Frame(body, bg=T["card"])
            top.pack(fill="x")
            end = "NOW" if live else s["end"].strftime("%H:%M" if s["end"].date() == d0 else "%b %d %H:%M")
            tk.Label(top, text=f"#{i}  {s['start']:%H:%M} → {end}", bg=T["card"], fg=T["text"],
                     font=(DISPLAY, 13)).pack(side="left")
            tk.Label(top, text=f"{self.sym()}{s['kwh'] * rate:,.2f}", bg=T["card"], fg=T["red"],
                     font=(DISPLAY, 13)).pack(side="right")
            avg = f" · AVG {s['kwh'] * 3_600_000 / s['secs']:.0f} W" if s["secs"] else ""
            tk.Label(body, text=f"{hm(s['secs'])} · {s['kwh']:.3f} kWh · PEAK {s['peak']:.0f} W{avg}",
                     bg=T["card"], fg=T["text2"], font=(MONO, 8)).pack(anchor="w")
            tk.Label(body, text=f"HEAVY {hm(s['heavy'])} · SCREEN {hm(s['screen'])}", bg=T["card"], fg=T["text2"],
                     font=(MONO, 8)).pack(anchor="w")
            bar = tk.Canvas(body, height=5, bg=T["card"], highlightthickness=0)
            bar.pack(fill="x", pady=(5, 0))
            bar.bind("<Configure>", lambda e, b=bar, p=s["parts"]: self.paint_parts_bar(b, p))

    def paint_parts_bar(self, cv, parts_kwh):
        cv.delete("all")
        total, x, w = sum(parts_kwh) or 1, 0.0, cv.winfo_width()
        for p, k in zip(PARTS, parts_kwh):
            cv.create_rectangle(x, 0, x + w * k / total, 5, fill=PART_INK[p], outline="")
            x += w * k / total

    # ---- History: bills by billing cycle, and apps like Digital Wellbeing ----
    def build_history(self, f):
        f.columnconfigure(0, weight=1)
        f.rowconfigure(1, weight=1)
        _, self.hist_sub, h = self.header(f, "HISTORY", "")
        views, self.hist_paint = self.tabs(h, ("Bills", "Apps"), self.hist_view, self.show_hist)
        views.configure(bg=T["page"])
        views.pack(side="left", padx=(6, 0), pady=(10, 0))
        self.next_btn = self.button(h, "Next ›", lambda: self.shift(1))
        self.next_btn.pack(side="right")
        self.hist_lbl = tk.Label(h, text="", bg=T["page"], fg=T["text"], font=(DISPLAY, 16), width=22)
        self.hist_lbl.pack(side="right")
        self.button(h, "‹ Prev", lambda: self.shift(-1)).pack(side="right")
        self.range_tabs, self.range_paint = self.tabs(h, ("Day", "Week", "Cycle"), self.app_range, self.set_app_range)
        self.range_tabs.configure(bg=T["page"])

        bills = self.hist_pages = {"Bills": tk.Frame(f, bg=T["page"]), "Apps": tk.Frame(f, bg=T["page"])}
        bf = bills["Bills"]
        bf.columnconfigure(0, weight=1, uniform="h")
        bf.columnconfigure(1, weight=3, uniform="h")
        bf.rowconfigure(0, weight=1)
        bf.rowconfigure(1, weight=1)
        card, self.h_title, self.h_total, self.h_rows = self.summary_card(
            bf, ["Energy", "PC on", "Screen on", "Heavy load", "Sessions", "Days with use", "vs cycle before"], big=32)
        card.grid(row=0, column=0, rowspan=2, sticky="nsew", padx=(0, 14))
        self.h_status = card.cap("", pady=(20, 0))
        d = Card(bf, pad=20)
        d.grid(row=0, column=1, sticky="nsew")
        self.day_head = d.cap("")
        self.hday_fig, self.hday_cv = self.chart(d.body, 3)
        y = Card(bf, pad=20)
        y.grid(row=1, column=1, sticky="nsew", pady=(14, 0))
        self.year_head = y.cap("")
        self.year_fig, self.year_cv = self.chart(y.body, 3)

        af = bills["Apps"]
        af.columnconfigure(0, weight=2, uniform="a")
        af.columnconfigure(1, weight=3, uniform="a")
        af.rowconfigure(0, weight=1)
        st = Card(af, pad=22)
        st.grid(row=0, column=0, sticky="nsew", padx=(0, 14))
        st.cap("Screen time")
        self.st_total = st.label("-", 40, font=DISPLAY)
        self.st_sub = st.cap("")
        self.st_fig, self.st_cv = self.chart(st.body, 2.4)
        self.app_detail = st.cap("", fg=T["text"], pady=(12, 0))
        self.app_fig, self.app_cv = self.chart(st.body, 1.6)
        lst = Card(af, pad=22)
        lst.grid(row=0, column=1, sticky="nsew")
        top = tk.Frame(lst.body, bg=T["card"])
        top.pack(fill="x")
        tk.Label(top, text="APPS", bg=T["card"], fg=T["text"], font=(DISPLAY, 16)).pack(side="left")
        tk.Label(top, text="TIME IN FRONT · TIME OPEN · ENERGY THEY MADE THE CPU AND GPU USE (ESTIMATE)", bg=T["card"],
                 fg=T["text2"], font=(MONO, 8)).pack(side="left", padx=12, pady=(5, 0))
        sort, self.sort_paint = self.tabs(top, ("Time", "Open", "Energy"), self.app_sort, self.set_app_sort)
        sort.pack(side="right")
        holder = self.app_holder = tk.Canvas(lst.body, bg=T["card"], highlightthickness=0)
        holder.pack(fill="both", expand=True, pady=(12, 0))
        self.app_rows, self.app_shown = [], None
        holder.bind("<Configure>", lambda e: self.paint_apps())
        holder.bind("<Button-1>", self.click_app)
        wheel = lambda e: holder.yview_scroll(-e.delta // 120, "units")
        holder.bind("<Enter>", lambda e: holder.bind_all("<MouseWheel>", wheel))
        holder.bind("<Leave>", lambda e: holder.unbind_all("<MouseWheel>"))
        self.show_hist(self.hist_view, draw=False)

    def show_hist(self, name, draw=True):
        self.hist_view = name
        self.hist_paint(name)
        for pg in self.hist_pages.values():
            pg.grid_forget()
        self.hist_pages[name].grid(row=1, column=0, sticky="nsew")
        if name == "Apps":
            self.range_tabs.pack(side="right", padx=(0, 14))
            self.range_paint(self.app_range)
        else:
            self.range_tabs.pack_forget()
        if draw:
            self.draw_history()

    def set_app_range(self, name):
        self.app_range = name
        self.range_paint(name)
        self.draw_history()

    def set_app_sort(self, name):
        self.app_sort = name
        self.sort_paint(name)
        self.draw_apps()

    def app_bounds(self):
        d = self.app_day
        if self.app_range == "Day":
            return datetime.combine(d, datetime.min.time()), datetime.combine(d + timedelta(days=1), datetime.min.time())
        if self.app_range == "Week":
            s0 = d - timedelta(days=(d.weekday() + 1) % 7)  # weeks start on Sunday, as in the calendar
            return datetime.combine(s0, datetime.min.time()), datetime.combine(s0 + timedelta(days=7), datetime.min.time())
        return self.cycle(datetime.combine(d, datetime.max.time()))

    def icon_for(self, app, path):
        key = (app, T["card"])
        if key not in self.icons:
            img = exe_icon(path, T["card"]) if path else None
            if img is None:  # no icon: a square with its first letter
                from PIL import ImageDraw
                from scene3d import font as pfont
                img = Image.new("RGB", (24, 24), tuple(int(T["track"][i:i + 2], 16) for i in (1, 3, 5)))
                ImageDraw.Draw(img).text((12, 12), app[:1].upper(), fill=T["text"], font=pfont("display", 15), anchor="mm")
            self.icons[key] = ImageTk.PhotoImage(img)
        return self.icons[key]

    def draw_apps(self):
        start, end = self.app_bounds()
        s_, e_ = start.isoformat(), end.isoformat()
        rows = app_totals(self.con, s_, e_, order=self.app_sort.lower(), limit=-1)
        # every app you had in front or open, however briefly; background-only processes only if they used 0.5 Wh+
        rows = [r for r in rows if (r[3] or 0) > 0 or (r[5] or 0) > 0 or (r[4] or 0) >= 0.0005]
        self.app_rows = rows
        self.paint_apps()
        if self.app_shown != (self.app_sort, s_):  # back to the top for a new list, not on a click or refresh
            self.app_shown = (self.app_sort, s_)
            self.app_holder.yview_moveto(0)
        self.draw_app_detail(rows)

    def paint_apps(self):
        """The list, drawn on one canvas: a widget per label made each click rebuild ~500 widgets."""
        cv, w = self.app_holder, self.app_holder.winfo_width()
        cv.delete("all")
        if not self.app_rows:
            cv.create_text(0, 0, anchor="nw", fill=T["text2"], font=(FONT, 10),
                           text="No app use recorded in this range yet. Apps are tracked from now on.")
        col = {"Time": 3, "Open": 5}.get(self.app_sort, 4)
        top_val = max((r[col] or 0 for r in self.app_rows), default=0) or 1
        for i, row in enumerate(self.app_rows):
            app, title, path, secs, kwh, opened = row
            on, y = app == self.app_sel, i * APP_ROW
            if on:
                cv.create_rectangle(0, y, 3, y + 35, fill=T["red"], outline="")
            cv.create_image(12, y + 5, image=self.icon_for(app, path), anchor="nw")
            cv.create_text(50, y + 13, text=(title or app)[:48], anchor="w", fill=T["text"], font=(FONT, 11))
            if self.app_sort == "Open":
                big, small = (hm(opened) if opened else "NOT TRACKED"), (f"{hm(secs)} IN FRONT" if secs else "")
            else:
                big, small = (hm(secs) if secs else "BACKGROUND"), (f"{hm(opened)} OPEN" if opened else "")
            x = w - 2
            for text, ink, f in ((f"{kwh:.3f} kWh", T["text2"], (MONO, 8)), (small, T["text2"], (MONO, 8)),
                                 (big, T["text"], (DISPLAY, 13))):
                if text:
                    x = cv.bbox(cv.create_text(x, y + 13, text=text, anchor="e", fill=ink, font=f))[0] - 14
            cv.create_rectangle(47, y + 29, w, y + 33, fill=T["track"], outline="")
            cv.create_rectangle(47, y + 29, 47 + (w - 47) * (row[col] or 0) / top_val, y + 33,
                                fill=T["red"] if on else T["ink"], outline="")
        cv.configure(scrollregion=(0, 0, w, max(len(self.app_rows) * APP_ROW, 1)),
                     cursor="hand2" if self.app_rows else "")

    def click_app(self, e):
        i = int(self.app_holder.canvasy(e.y) // APP_ROW)
        if 0 <= i < len(self.app_rows):
            self.select_app(self.app_rows[i][0])

    def select_app(self, app):
        self.app_sel = None if app == self.app_sel else app
        self.draw_apps()

    def draw_app_detail(self, rows):
        ax = self.app_fig.gca()
        ax.clear()
        row = next((r for r in rows if r[0] == self.app_sel), None)
        if not row:
            self.app_detail.configure(text="CLICK AN APP FOR ITS OWN CHART")
            ax.set_axis_off()
            self.app_cv.draw_idle()
            return
        app, title, path, secs, kwh, opened = row
        start, end = self.app_bounds()
        hourly = self.app_range == "Day"
        data = app_daily(self.con, app, start.isoformat(), end.isoformat(), 13 if hourly else 10)
        keys = self.range_keys(start, end, hourly)
        vals = [data.get(k, (0, 0))[0] / 3600 for k in keys]
        avg = kwh * 3_600_000 / secs if secs else 0
        self.app_detail.configure(text=f"{(title or app).upper()} · {hm(secs)} IN FRONT · {hm(opened or 0)} OPEN · {kwh:.3f} kWh"
                                       + (f" · AVG {avg:.0f} W EXTRA WHILE IN USE" if secs else ""))
        ax.set_axis_on()
        ax.bar(range(len(keys)), vals, color=T["red"], width=0.66)
        self.range_ticks(ax, keys, hourly)
        ax.yaxis.set_major_formatter(lambda v, _: f"{v:.1f}h" if v < 10 else f"{v:.0f}h")
        self.app_fig.tight_layout(pad=0.4)
        self.app_cv.draw_idle()

    def range_keys(self, start, end, hourly):
        if hourly:
            return [(start + timedelta(hours=i)).strftime("%Y-%m-%dT%H") for i in range(24)]
        n = (end.date() - start.date()).days + (1 if end.time() > datetime.min.time() else 0)
        return [(start.date() + timedelta(days=i)).isoformat() for i in range(max(n, 1))]

    def range_ticks(self, ax, keys, hourly):
        if hourly:
            ax.set_xticks(range(0, 24, 3), [f"{h:02d}" for h in range(0, 24, 3)])
        else:
            step = 1 if len(keys) <= 8 else 3
            ax.set_xticks(range(0, len(keys), step), [date.fromisoformat(k).strftime("%a" if len(keys) <= 8 else "%d")
                                                      for k in keys[::step]])
        ax.set_xlim(-0.6, len(keys) - 0.4)

    def draw_screen_time(self):
        start, end = self.app_bounds()
        hourly = self.app_range == "Day"
        data = screen_time(self.con, start.isoformat(), end.isoformat(), 13 if hourly else 10)
        keys = self.range_keys(start, end, hourly)
        vals = [data.get(k, 0) / 3600 for k in keys]
        total = sum(data.values())
        self.st_total.configure(text=hm(total))
        days = max(len(keys), 1) if not hourly else 1
        label = {"Day": self.app_day.strftime("%A %d %B"), "Week": f"WEEK OF {start:%b %d}",
                 "Cycle": f"{start:%b %d} – {end:%b %d}"}[self.app_range]
        self.st_sub.configure(text=f"{label} · " + (f"DAILY AVERAGE {hm(total / days)}" if not hourly else "BY HOUR"))
        self.hist_lbl.configure(text=label.upper())
        self.next_btn.set_enabled(end <= datetime.now())
        ax = self.st_fig.gca()
        ax.clear()
        now_key = datetime.now().strftime("%Y-%m-%dT%H") if hourly else self.app_day.isoformat()
        ax.bar(range(len(keys)), vals, width=0.66, color=[T["red"] if k == now_key else T["ink"] for k in keys])
        self.range_ticks(ax, keys, hourly)
        ax.yaxis.set_major_formatter(lambda v, _: f"{v:.1f}h" if v < 10 else f"{v:.0f}h")
        self.st_fig.tight_layout(pad=0.4)
        self.st_cv.draw_idle()

    def shift(self, n):
        if self.hist_view == "Apps":
            if self.app_range == "Cycle":
                start, end = self.app_bounds()
                self.app_day = (end if n > 0 else start - timedelta(days=1)).date()
            else:
                self.app_day += timedelta(days=n * (1 if self.app_range == "Day" else 7))
            self.draw_history()
            return
        start, end = self.cycle(self.hist_start)
        self.hist_start = end if n > 0 else self.cycle(start - timedelta(seconds=1))[0]
        self.draw_history()

    def draw_history(self):
        if self.hist_view == "Apps":
            self.hist_sub.configure(text="LIKE DIGITAL WELLBEING")
            self.draw_screen_time()
            self.draw_apps()
            return
        self.hist_sub.configure(text="BY BILLING CYCLE")
        start, end = self.cycle(self.hist_start)
        self.hist_start = start
        self.hist_lbl.configure(text=f"{start:%b %d} – {end:%b %d %Y}".upper())
        self.next_btn.set_enabled(end <= datetime.now())
        self.worker.ask("bills", lambda con: self.job_bills(con, start, end), self.got_bills)

    def job_bills(self, con, start, end):
        """Worker thread: everything the Bills page shows for the cycle start..end."""
        t, s_, e_ = self.cfg["heavy_threshold"], start.isoformat(), end.isoformat()
        cycles = self.past_cycles(start)
        return dict(
            start=start, end=end, cycles=cycles,
            rows=[(totals(con, t, s.isoformat(), e.isoformat()) or [EMPTY])[0] for s, e in cycles],
            daily={r[0]: r for r in totals(con, t, s_, e_, keylen=10)},
            n_sess=sum(session_starts(con, s_, e_).values()), flags=anomaly.per_key(con, s_, e_, 10),
            # Locked scale: the costliest day on record, so any two cycles compare by eye.
            peak=con.execute("SELECT MAX(k) FROM (SELECT SUM(watts*secs)/3600000.0 AS k FROM samples "
                             "GROUP BY substr(ts,1,10))").fetchone()[0] or 0,
            marks=[con.execute("SELECT COUNT(*) FROM anomalies WHERE ts >= ? AND ts < ?",
                               (s.isoformat(), e.isoformat())).fetchone()[0] for s, e in cycles])

    def got_bills(self, res):
        start, end, cycles, rows, daily = (res[k] for k in ("start", "end", "cycles", "rows", "daily"))
        if self.page != "History" or self.hist_view == "Apps":
            return
        if start != self.hist_start:  # you stepped to another cycle while this one loaded
            return self.draw_history()
        row, before, n_sess, peak = rows[-1], rows[-2], res["n_sess"], res["peak"]
        current = start <= datetime.now() < end
        self.h_title.configure(text="CYCLE COST")
        self.h_total.configure(text=self.peso(row[4]))
        self.h_status.configure(text="IN PROGRESS" if current else "CLOSED CYCLE")
        diff = f"{(row[4] / before[4] - 1) * 100:+.0f}%" if before[4] and row[4] else "-"
        for k, v in {"Energy": f"{row[4]:.2f} kWh", "PC on": hm(row[1]), "Screen on": hm(row[2]),
                     "Heavy load": hm(row[3]), "Sessions": str(n_sess), "Days with use": str(len(daily)),
                     "vs cycle before": diff}.items():
            self.h_rows[k].configure(text=v)

        last = (end - timedelta(seconds=1)).date()
        days = [start.date() + timedelta(days=i) for i in range((last - start.date()).days + 1)]
        self.day_head.configure(text="COST PER DAY · SAME SCALE EVERY CYCLE")
        self.stacked(self.hday_fig, list(range(len(days))), [daily.get(d.isoformat(), EMPTY) for d in days],
                     [str(d.day) if i % 2 == 0 else "" for i, d in enumerate(days)],
                     ymax=peak * self.cfg["rate_per_kwh"] * 1.2 or None,
                     marks=[res["flags"].get(d.isoformat(), 0) for d in days])
        self.hday_cv.draw_idle()

        self.year_head.configure(text=f"COST PER CYCLE · LAST 12 · TOTAL {self.peso(sum(r[4] for r in rows))}")
        self.stacked(self.year_fig, list(range(12)), rows, [s.strftime("%b %d") for s, _ in cycles], highlight=11,
                     marks=res["marks"])
        self.year_cv.draw_idle()

    def stacked(self, fig, xs, rows, labels, highlight=None, ymax=None, marks=None):
        """Bars in money, stacked by part, so a tall bar shows which part made it tall."""
        ax = fig.gca()
        ax.clear()
        rate = self.cfg["rate_per_kwh"]
        bottom = [0.0] * len(xs)
        for i, p in enumerate(PARTS):
            vals = [r[5 + i] * rate for r in rows]
            ax.bar(xs, vals, bottom=bottom, color=PART_INK[p], width=0.66, label=PART_NAME[p])
            bottom = [b + v for b, v in zip(bottom, vals)]
        rest = [max(r[4] * rate - b, 0) for r, b in zip(rows, bottom)]
        if any(v > 0.001 for v in rest):
            ax.bar(xs, rest, bottom=bottom, color=T["track"], width=0.66, label="Before part tracking")
        # Legend above the plot, before any dimming, so its swatches stay full colour.
        ax.legend(loc="lower left", bbox_to_anchor=(0, 1.0), ncol=6, fontsize=8, labelcolor=T["text2"],
                  handlelength=1, columnspacing=1.2, borderaxespad=0.2)
        if highlight is not None:
            for b in ax.patches:
                if round(b.get_x() + b.get_width() / 2) != highlight:
                    b.set_alpha(T["dim"])
        ax.set_xticks(xs, labels)
        ax.set_xlim(min(xs) - 0.6, max(xs) + 0.6)
        tallest = max(r[4] * rate for r in rows)
        ax.set_ylim(0, ymax or (tallest * 1.15 if tallest else 1))
        ax.yaxis.set_major_formatter(lambda v, _: f"{self.sym()}{v:,.2f}" if v < 10 else f"{self.sym()}{v:,.0f}")
        top = ax.get_ylim()[1]
        for x, r, n in zip(xs, rows, marks or []):  # a red marker over bars with anomalies
            if n:
                ax.plot(x, min(r[4] * rate + top * 0.04, top * 0.96), marker="v", ms=5, color=T["red"], clip_on=False)
        fig.tight_layout(pad=0.5)

    # ---- small controls ----
    def check(self, parent, text, value, cmd, bg=None):
        var = tk.BooleanVar(value=value)
        cb = tk.Checkbutton(parent, text=text, variable=var, command=lambda: cmd(var.get()), bg=bg or T["card"],
                            fg=T["text"], selectcolor=T["entry"], activebackground=bg or T["card"],
                            activeforeground=T["text"], font=(FONT, 10), highlightthickness=0, anchor="w")
        cb.var = var
        return cb

    def entry(self, parent, value, width=10):
        e = tk.Entry(parent, width=width, bg=T["entry"], fg=T["text"], insertbackground=T["text"], relief="flat",
                     font=(MONO, 10), highlightthickness=1, highlightbackground=T["line"], highlightcolor=T["red"],
                     selectbackground=T["red"], selectforeground=WHITE)
        e.insert(0, str(value))
        return e

    def choice(self, parent, var, options):
        m = tk.OptionMenu(parent, var, *options)
        m.configure(bg=T["entry"], fg=T["text"], activebackground=T["btn_hover"], activeforeground=T["text"],
                    highlightthickness=1, highlightbackground=T["line"], relief="flat", font=(MONO, 9), bd=0)
        m["menu"].configure(bg=T["card"], fg=T["text"], activebackground=T["red"], activeforeground=WHITE)
        return m

    def section(self, parent, text, row, col=0, span=4):
        tk.Label(parent, text=text.upper(), bg=T["card"], fg=T["text2"], font=(MONO, 8)).grid(
            row=row, column=col, columnspan=span, sticky="w", pady=(16, 6))

    # ---- Widget ----
    def build_widget_page(self, f):
        f.columnconfigure(1, weight=1)
        self.header(f, "WIDGET", "A SMALL PANEL ON YOUR DESKTOP")
        o = self.widget_opts()
        card = Card(f, pad=26)
        card.grid(row=1, column=0, sticky="nw")
        card.configure(width=600, height=600)
        b = card.body
        self.check(b, "Show the widget on the desktop", o["show"], lambda v: self.set_widget("show", v)).grid(
            row=0, column=0, columnspan=2, sticky="w")
        self.section(b, "Size", 1)
        seg, p1 = self.tabs(b, tuple(WIDGET_SIZES), o["size"], lambda n: (self.set_widget("size", n), p1(n)))
        seg.grid(row=2, column=0, columnspan=2, sticky="w")
        self.section(b, "Where it sits", 3)
        pins = {"On top": "top", "On the desktop": "desktop", "Normal window": "normal"}
        seg2, p2 = self.tabs(b, tuple(pins), next(k for k, v in pins.items() if v == o["pin"]),
                             lambda n: (self.set_widget("pin", pins[n]), p2(n)))
        seg2.grid(row=4, column=0, columnspan=2, sticky="w")
        self.section(b, "Opacity", 5)
        sc = tk.Scale(b, from_=0.3, to=1.0, resolution=0.05, orient="horizontal", length=260, bg=T["card"],
                      fg=T["text2"], troughcolor=T["track"], highlightthickness=0, bd=0, activebackground=T["red"],
                      font=(MONO, 8))
        sc.set(o["opacity"])
        sc.configure(command=lambda v: self.set_widget("opacity", float(v)))
        sc.grid(row=6, column=0, columnspan=2, sticky="w")
        self.section(b, "What it shows", 7)
        for i, (k, label) in enumerate(WIDGET_ITEMS.items()):
            self.check(b, label, k in o["items"], lambda v, k=k: self.set_widget_item(k, v)).grid(
                row=8 + i // 2, column=i % 2, sticky="w", padx=(0, 20))
        tk.Label(b, text="Drag the widget to move it. Double-click it to open this window;\n"
                         "right-click it to hide it.", bg=T["card"], fg=T["text2"], font=(FONT, 9),
                 justify="left").grid(row=12, column=0, columnspan=2, sticky="w", pady=(20, 8))
        self.button(b, "Move it back to the corner", self.reset_widget_pos).grid(row=13, column=0, sticky="w")
        prev = tk.Frame(f, bg=T["page"])
        prev.grid(row=1, column=1, sticky="nw", padx=40)
        tk.Label(prev, text="PREVIEW", bg=T["page"], fg=T["text2"], font=(MONO, 8)).pack(anchor="w", pady=(0, 10))
        self.widget_preview = tk.Label(prev, bg=T["page"], bd=0)
        self.widget_preview.pack(anchor="w")

    def widget_opts(self):
        o = self.cfg.setdefault("widget", dict(WIDGET_DEFAULT))
        for k, v in WIDGET_DEFAULT.items():
            o.setdefault(k, list(v) if isinstance(v, list) else v)
        return o

    def set_widget(self, key, value):
        self.widget_opts()[key] = value
        self.save_cfg()
        if key == "pin" and self.widget.win is not None:
            self.widget.destroy()  # rebuilt with the new behaviour
        self.widget.apply()
        self.paint_widget_preview()

    def set_widget_item(self, key, on):
        items = self.widget_opts()["items"]
        if on and key not in items:
            items.append(key)
        elif not on and key in items:
            items.remove(key)
        self.set_widget("items", items)

    def reset_widget_pos(self):
        o = self.widget_opts()
        o["x"] = o["y"] = None
        self.widget.destroy()
        self.save_cfg()
        self.widget.apply()

    def widget_data(self):
        s, row = self.sampler.latest, self.dash["row"]
        sess = self.dash["session"]
        return dict(watts=s["watts"], hot=bool(self.hot()), cost=self.peso(row[4]), today=self.peso(self.dash["today"][4]),
                    session=hm(sess["secs"]) if sess else "-", cpu=s["cpu"], gpu=s["gpu"], cpu_temp=s.get("cpu_temp"),
                    gpu_temp=s.get("gpu_temp"), spark=[r[1] for r in self.dash["trace"]])

    def paint_widget_preview(self):
        if self.page != "Widget" or not hasattr(self, "widget_preview"):
            return
        from PIL import ImageChops
        from widget import KEY
        img = render(self.widget_data(), self.widget_opts(), T)
        # The cut corners show the page colour here instead of the see-through key.
        bg = Image.new("RGB", img.size, tuple(int(T["page"][i:i + 2], 16) for i in (1, 3, 5)))
        keyed = Image.new("RGB", img.size, tuple(int(KEY[i:i + 2], 16) for i in (1, 3, 5)))
        bg.paste(img, mask=ImageChops.difference(img, keyed).convert("L").point(lambda v: 255 if v else 0))
        self.wprev_photo = ImageTk.PhotoImage(bg)
        self.widget_preview.configure(image=self.wprev_photo)

    # ---- Settings ----
    def build_settings(self, f):
        f.columnconfigure(0, weight=1)
        f.rowconfigure(1, weight=1)
        _, _, h = self.header(f, "SETTINGS", "")
        tabs = ("General", "Parts", "Setup", "Dashboard", "Look")
        seg, self.set_paint = self.tabs(h, tabs, self.settings_tab, self.show_settings)
        seg.configure(bg=T["page"])
        seg.pack(side="left", padx=(16, 0), pady=(10, 0))
        self.set_pages = {}
        for name in tabs:
            pg = tk.Frame(f, bg=T["page"])
            getattr(self, "settings_" + name.lower())(pg)
            self.set_pages[name] = pg
        self.show_settings(self.settings_tab)

    def show_settings(self, name):
        self.settings_tab = name
        self.set_paint(name)
        for pg in self.set_pages.values():
            pg.grid_forget()
        self.set_pages[name].grid(row=1, column=0, sticky="nsew")

    def settings_general(self, f):
        card = Card(f, pad=26)
        card.grid(row=0, column=0, sticky="nw")
        card.configure(width=920, height=600)
        b = card.body
        tk.Label(b, text="APPEARANCE", bg=T["card"], fg=T["text2"], font=(MONO, 8)).grid(row=0, column=0, sticky="w")
        seg, _ = self.tabs(b, ("Match Windows", "Light", "Dark"),
                           {"system": "Match Windows", "light": "Light", "dark": "Dark"}[self.cfg.get("theme", "system")],
                           lambda n: self.set_theme_choice({"Match Windows": "system"}.get(n, n.lower())))
        seg.grid(row=0, column=1, columnspan=3, sticky="w", padx=(18, 0))
        tk.Frame(b, bg=T["line"], height=1).grid(row=1, column=0, columnspan=4, sticky="ew", pady=14)
        self.entries = {}
        for i, key in enumerate(LABELS):
            col, r = (0, i + 2) if i < 10 else (2, i - 8)
            tk.Label(b, text=LABELS[key], bg=T["card"], fg=T["text"], font=(FONT, 10)).grid(row=r, column=col, sticky="w", pady=4)
            wide = key in ("cpu_name", "gpu_name", "monitor_name")
            e = self.entry(b, self.cfg[key], 26 if wide else 10)
            e.grid(row=r, column=col + 1, padx=(18, 40), pady=4, ipady=4, ipadx=6, sticky="w")
            self.entries[key] = e
        tk.Label(b, text="The billing cycle sets the money on the Dashboard. It runs\nfrom this day and time each "
                         "month to the same moment the\nnext month. Day 31 falls on a short month's last day.",
                 bg=T["card"], fg=T["text2"], font=(FONT, 9), justify="left").grid(row=8, column=2, columnspan=2,
                                                                                   rowspan=3, sticky="nw", pady=(10, 0))
        self.autostart = tk.BooleanVar(value=STARTUP.exists())
        tk.Checkbutton(b, text="Start with Windows, so tracking continues after every restart", variable=self.autostart,
                       command=self.toggle_autostart, bg=T["card"], fg=T["text"], selectcolor=T["entry"],
                       activebackground=T["card"], activeforeground=T["text"], font=(FONT, 10),
                       highlightthickness=0).grid(row=13, column=0, columnspan=3, sticky="w", pady=(18, 0))
        self.save_msg = tk.Label(b, text="", bg=T["card"], fg=T["text2"], font=(FONT, 10), wraplength=440, justify="left")
        self.save_msg.grid(row=14, column=0, columnspan=2, sticky="w", pady=18)
        self.button(b, "Save settings", self.save, primary=True).grid(row=14, column=2, columnspan=2, sticky="e")
        info = tk.Frame(f, bg=T["page"])
        info.grid(row=0, column=1, sticky="nw", padx=28)
        self.data_info = {}
        for key, title in (("history", "HISTORY"), ("strip", "RUNNING IN THE BACKGROUND"), ("temps", "TEMPERATURES")):
            tk.Label(info, text=title, bg=T["page"], fg=T["text"], font=(MONO, 9)).pack(anchor="w", pady=(0, 4))
            l = tk.Label(info, text="", bg=T["page"], fg=T["text2"], font=(FONT, 10), justify="left")
            l.pack(anchor="w", pady=(0, 18))
            self.data_info[key] = l
        self.button(info, "Quit NeoN PC Monitor", self.quit).pack(anchor="w")

    def settings_parts(self, f):
        card = Card(f, pad=26)
        card.grid(row=0, column=0, sticky="nw")
        card.configure(width=1040, height=700)
        b = card.body
        tk.Label(b, text="YOUR OWN PARTS", bg=T["card"], fg=T["text"], font=(DISPLAY, 16)).grid(row=0, column=0,
                                                                                              columnspan=6, sticky="w")
        tk.Label(b, text="Speakers, a lamp, a router, an extra fan: anything you want counted. Each gets a card on "
                         "the Dashboard and a model in the 3D setup.\nRemoving a part only hides it; what it used "
                         "stays in your history.", bg=T["card"], fg=T["text2"], font=(FONT, 9), justify="left").grid(
            row=1, column=0, columnspan=6, sticky="w", pady=(4, 14))
        outer = b
        cv, b = scrollable(outer, T["card"])
        cv.configure(width=990, height=430)
        cv.grid(row=2, column=0, columnspan=6, sticky="nw")
        for i, head in enumerate(("NAME", "WATTS", "DRAWS POWER", "THROUGH THE PSU", "3D MODEL", "")):
            tk.Label(b, text=head, bg=T["card"], fg=T["text2"], font=(MONO, 8)).grid(row=2, column=i, sticky="w", padx=(0, 14))
        self.part_edit = []
        whens = {v: k for k, v in WHEN.items()}
        r = 3
        for x in self.cfg.get("extra_parts", []):
            if x.get("hidden"):
                continue
            name = self.entry(b, x["name"], 22)
            name.grid(row=r, column=0, sticky="w", pady=4, ipady=3, padx=(0, 14))
            watts = self.entry(b, x["watts"], 7)
            watts.grid(row=r, column=1, sticky="w", ipady=3, padx=(0, 14))
            when = tk.StringVar(value=WHEN.get(x.get("when", "pc")))
            self.choice(b, when, list(WHEN.values())).grid(row=r, column=2, sticky="w", padx=(0, 14))
            psu = tk.BooleanVar(value=bool(x.get("psu")))
            tk.Checkbutton(b, variable=psu, bg=T["card"], selectcolor=T["entry"], activebackground=T["card"],
                           highlightthickness=0).grid(row=r, column=3, sticky="w")
            model = tk.StringVar(value=MODEL_LABEL.get(x.get("model", "box"), MODEL_LABEL["box"]))
            self.choice(b, model, list(MODEL_LABEL.values())).grid(row=r, column=4, sticky="w", padx=(0, 14))
            model.trace_add("write", lambda *_, v=model, n=name, w=watts, wh=when, old=[x.get("model", "box")]:
                            self.model_defaults(v, n, w, wh, old))
            self.button(b, "Remove", lambda x=x: self.remove_part(x)).grid(row=r, column=5, sticky="w")
            self.part_edit.append((x, name, watts, when, psu, model, whens))
            r += 1
        b = outer
        self.button(b, "+ Add a part", self.add_part).grid(row=3, column=0, sticky="w", pady=(14, 0))
        self.parts_msg = tk.Label(b, text="", bg=T["card"], fg=T["text2"], font=(FONT, 10))
        self.parts_msg.grid(row=4, column=0, columnspan=4, sticky="w", pady=14)
        self.button(b, "Save parts", self.save_parts, primary=True).grid(row=4, column=4, columnspan=2, sticky="e")

    def model_defaults(self, var, name, watts, when, old):
        """Picking a model fills in its usual name, watts and power rule, unless you already typed your own."""
        new = MODEL_KEY.get(var.get(), "box")
        label, _, w, rule = MODELS[new]
        was = MODELS.get(old[0], MODELS["box"])
        if name.get().strip() in ("New part", was[0], ""):
            name.delete(0, "end")
            name.insert(0, label)
        if watts.get().strip() in (str(was[2]), str(float(was[2])), "5", "5.0"):
            watts.delete(0, "end")
            watts.insert(0, str(w))
        when.set(WHEN[rule])
        old[0] = new

    def add_part(self):
        if not self.save_parts(quiet=True):
            return
        self.cfg.setdefault("extra_parts", []).append(
            {"id": uuid.uuid4().hex[:6], "name": "New part", "watts": 5, "when": "pc", "psu": False, "model": "box"})
        self.save_cfg()
        self.build_ui()

    def remove_part(self, x):
        x["hidden"] = True  # history keeps its energy; only the card and model go away
        self.save_cfg()
        self.build_ui()

    def save_parts(self, quiet=False):
        for x, name, watts, when, psu, model, whens in self.part_edit:
            try:
                w = float(watts.get())
                if w < 0:
                    raise ValueError
            except ValueError:
                self.parts_msg.configure(text=f"Watts for {name.get()} needs a number of 0 or more.", fg=T["red"])
                return False
        for x, name, watts, when, psu, model, whens in self.part_edit:
            x.update(name=name.get().strip() or "Part", watts=float(watts.get()), when=whens[when.get()],
                     psu=psu.get(), model=MODEL_KEY.get(model.get(), "box"))
        self.save_cfg()
        if not quiet:
            self.build_ui()
        return True

    def settings_setup(self, f):
        card = Card(f, pad=26)
        card.grid(row=0, column=0, sticky="nw")
        card.configure(width=760, height=300)
        self.settings_desk(f)
        b = card.body
        tk.Label(b, text="3D SETUP", bg=T["card"], fg=T["text"], font=(DISPLAY, 16)).grid(row=0, column=0, sticky="w")
        tk.Label(b, text="To move things on the desk, press EDIT LAYOUT on the Dashboard's Setup card, click a thing\n"
                         "and drag it. R turns it 90°, the slider sizes it. It saves as you go.",
                 bg=T["card"], fg=T["text2"], font=(FONT, 10), justify="left").grid(row=1, column=0, columnspan=3,
                                                                                    sticky="w", pady=(6, 0))
        self.section(b, "RGB colour: fans, LED strips, keyboard", 2)
        sw = tk.Canvas(b, width=40, height=24, bg=T["card"], highlightthickness=1, highlightbackground=T["line"])
        sw.create_rectangle(0, 0, 41, 25, fill=self.cfg.get("rgb") or T["red"], outline="")
        sw.grid(row=3, column=0, sticky="w")
        self.button(b, "Choose colour", self.pick_rgb).grid(row=3, column=1, sticky="w", padx=10)
        self.button(b, "Same as accent", lambda: self.set_cfg("rgb", None, rebuild=True)).grid(row=3, column=2, sticky="w")
        self.section(b, "Layout", 4)
        self.button(b, "Put everything back where it was", lambda: (self.reset_layout(), self.build_ui())).grid(
            row=5, column=0, columnspan=2, sticky="w")

    def settings_desk(self, f):
        """Desk size, shape, material, legs and extras, and the keyboard, mouse and pad on it."""
        card = Card(f, pad=26)
        card.grid(row=1, column=0, sticky="nw", pady=(16, 0))
        card.configure(width=1000, height=470)
        b = card.body
        d = DESK | (self.cfg.get("desk") or {})
        pe = PERIPHERALS | (self.cfg.get("peripherals") or {})
        tk.Label(b, text="DESK", bg=T["card"], fg=T["text"], font=(DISPLAY, 16)).grid(row=0, column=0, sticky="w")
        rows = [("desk", "width", "Width (cm-ish)", [str(v) for v in range(500, 901, 50)] + ["680"]),
                ("desk", "depth", "Depth", [str(v) for v in range(180, 321, 20)] + ["230"]),
                ("desk", "shape", "Shape", SHAPES),
                ("desk", "material", "Top", list(MATERIALS)),
                ("desk", "legs", "Legs", LEGS),
                ("desk", "height", "Leg height", [str(v) for v in range(60, 161, 20)])]
        rows2 = [("peripherals", "keyboard", "Keyboard size", list(KEYBOARDS)),
                 ("peripherals", "pad", "Mouse pad size", list(PADS)),
                 ("peripherals", "pad_style", "Mouse pad", ["Lava", "Plain colour"])]
        for col, items in ((0, rows), (3, rows2)):
            for i, (group, key, text, opts) in enumerate(items):
                cur = (d if group == "desk" else pe)[key]
                tk.Label(b, text=text.upper(), bg=T["card"], fg=T["text2"], font=(MONO, 8)).grid(
                    row=i + 1, column=col, sticky="w", pady=4, padx=(0, 12))
                var = tk.StringVar(value=str(cur))
                self.choice(b, var, sorted(set(opts), key=lambda o: (len(o), o)) if key in ("width", "depth")
                            else opts).grid(row=i + 1, column=col + 1, sticky="w", padx=(0, 30))
                var.trace_add("write", lambda *_, g=group, k=key, v=var: self.set_sub(
                    g, k, int(v.get()) if k in ("width", "depth", "height") else v.get()))
        r = len(rows) + 1
        for i, (group, key, text) in enumerate((("desk", "riser", "Monitor riser"), ("desk", "shelf", "Shelf behind"),
                                                ("peripherals", "kb_rgb", "Keyboard RGB"))):
            self.check(b, text, (d if group == "desk" else pe)[key],
                       lambda v, g=group, k=key: self.set_sub(g, k, v)).grid(row=r, column=i * 2, columnspan=2,
                                                                            sticky="w", pady=(10, 0))
        self.section(b, "Colours", r + 1, span=6)
        for i, (group, key, text) in enumerate((("desk", "color", "Desk (custom top)"),
                                                ("peripherals", "kb_color", "Keyboard"),
                                                ("peripherals", "mouse_color", "Mouse"),
                                                ("peripherals", "pad_color", "Plain pad"))):
            cur = (d if group == "desk" else pe)[key]
            box = tk.Frame(b, bg=T["card"])
            box.grid(row=r + 2 + i // 2, column=(i % 2) * 3, columnspan=3, sticky="w", pady=4)
            sw = tk.Canvas(box, width=28, height=20, bg=T["card"], highlightthickness=1, highlightbackground=T["line"])
            sw.create_rectangle(0, 0, 29, 21, fill=cur, outline="")
            sw.pack(side="left")
            self.button(box, text, lambda g=group, k=key, c=cur: self.pick_sub_colour(g, k, c)).pack(side="left",
                                                                                                      padx=10)

    def set_sub(self, group, key, value):
        cur = self.cfg.setdefault(group, {})
        if cur.get(key) == value:
            return
        cur[key] = value
        if group == "desk" and key == "color":
            cur["material"] = "Custom colour"
        if group == "peripherals" and key == "pad_color":
            cur["pad_style"] = "Plain colour"
        self.save_cfg()
        self.build_ui()

    def pick_sub_colour(self, group, key, cur):
        c = colorchooser.askcolor(color=cur, title="Colour")[1]
        if c:
            self.set_sub(group, key, c)

    def pick_rgb(self):
        c = colorchooser.askcolor(color=self.cfg.get("rgb") or T["red"], title="RGB colour")[1]
        if c:
            self.set_cfg("rgb", c, rebuild=True)

    def settings_dashboard(self, f):
        card = Card(f, pad=26)
        card.grid(row=0, column=0, sticky="nw")
        card.configure(width=760, height=560)
        b = card.body
        tk.Label(b, text="DASHBOARD LAYOUT", bg=T["card"], fg=T["text"], font=(DISPLAY, 16)).grid(row=0, column=0,
                                                                                                 columnspan=4, sticky="w")
        tk.Label(b, text="Tick what to show and set the order. Cards fill the big slot first, then the tall one on "
                         "the right,\nthen the bottom row.", bg=T["card"], fg=T["text2"], font=(FONT, 9),
                 justify="left").grid(row=1, column=0, columnspan=4, sticky="w", pady=(4, 0))
        r = 2
        for kind, names in (("tiles", TILES), ("cards", CARDS)):
            self.section(b, "Top row" if kind == "tiles" else "Cards", r)
            r += 1
            lst = self.visible_list(kind)
            for i, (key, on) in enumerate(lst):
                self.check(b, names[key], on, lambda v, k=key, kd=kind: self.dash_toggle(kd, k, v)).grid(
                    row=r, column=0, sticky="w")
                up = self.button(b, "↑", lambda k=key, kd=kind: self.dash_move(kd, k, -1))
                up.grid(row=r, column=1, padx=4)
                up.set_enabled(i > 0)
                dn = self.button(b, "↓", lambda k=key, kd=kind: self.dash_move(kd, k, 1))
                dn.grid(row=r, column=2)
                dn.set_enabled(i < len(lst) - 1)
                r += 1

    def dash_toggle(self, kind, key, on):
        lst = self.visible_list(kind)
        for item in lst:
            if item[0] == key:
                item[1] = on
        self.cfg["dashboard"][kind] = lst
        self.save_cfg()
        self.build_ui()

    def dash_move(self, kind, key, d):
        lst = self.visible_list(kind)
        i = [k for k, _ in lst].index(key)
        j = min(max(i + d, 0), len(lst) - 1)
        lst[i], lst[j] = lst[j], lst[i]
        self.cfg["dashboard"][kind] = lst
        self.save_cfg()
        self.build_ui()

    def settings_look(self, f):
        card = Card(f, pad=26)
        card.grid(row=0, column=0, sticky="nw")
        card.configure(width=860, height=600)
        b = card.body
        tk.Label(b, text="LOOK AND MOTION", bg=T["card"], fg=T["text"], font=(DISPLAY, 16)).grid(row=0, column=0,
                                                                                               columnspan=6, sticky="w")
        self.section(b, "Accent colour", 1, span=8)
        cur = self.cfg.get("accent") or ACCENTS["Portfolio red"]
        for i, (name, col) in enumerate(ACCENTS.items()):
            cell = tk.Frame(b, bg=T["card"], cursor="hand2")
            cell.grid(row=2, column=i, sticky="w", padx=(0, 10))
            sw = tk.Canvas(cell, width=44, height=30, bg=T["card"], highlightthickness=2,
                           highlightbackground=T["text"] if col == cur else T["card"])
            sw.create_rectangle(0, 0, 47, 33, fill=col, outline="")
            sw.pack()
            tk.Label(cell, text=name.upper(), bg=T["card"], fg=T["text2"], font=(MONO, 7)).pack()
            for w in (cell, sw):
                w.bind("<Button-1>", lambda e, c=col: self.set_cfg("accent", None if c == ACCENTS["Portfolio red"] else c,
                                                                   rebuild=True))
        self.button(b, "Custom…", self.pick_accent).grid(row=2, column=len(ACCENTS), sticky="w")

        self.section(b, "Frame rate", 3, span=8)
        cur_fps = next((k for k, v in FPS.items() if v == self.cfg.get("fps", 60)), "60")
        seg, p1 = self.tabs(b, tuple(FPS), cur_fps, lambda n: (self.set_cfg("fps", FPS[n]), p1(n)))
        seg.grid(row=4, column=0, columnspan=6, sticky="w")
        tk.Label(b, text="Unlimited draws as fast as your PC allows and can use a whole CPU core while the Dashboard "
                         "is open.\nThe window only animates while it is open on the Dashboard.", bg=T["card"],
                 fg=T["text2"], font=(FONT, 9), justify="left").grid(row=5, column=0, columnspan=8, sticky="w", pady=(6, 0))
        self.section(b, "3D quality", 6, span=8)
        seg2, p2 = self.tabs(b, tuple(QUALITY), self.cfg.get("quality", "High"),
                             lambda n: (self.set_cfg("quality", n), p2(n)))
        seg2.grid(row=7, column=0, columnspan=6, sticky="w")
        tk.Label(b, text="High: smooth edges and glow. Balanced: glow. Power saver: neither, lightest on the CPU.",
                 bg=T["card"], fg=T["text2"], font=(FONT, 9)).grid(row=8, column=0, columnspan=8, sticky="w", pady=(6, 0))
        self.section(b, "Motion and texture", 9, span=8)
        for i, (key, text, default, rebuild) in enumerate((("fan_spin", "Fans spin faster under load", True, False),
                                                           ("reduce_motion", "Reduce motion (no camera glides)", False, False),
                                                           ("grain", "Grain texture on the page", True, True),
                                                           ("show_fps", "Show the frame rate on the Setup card", False, False))):
            self.check(b, text, self.cfg.get(key, default), lambda v, k=key, rb=rebuild: self.set_cfg(k, v, rebuild=rb)).grid(
                row=10 + i // 2, column=(i % 2) * 4, columnspan=4, sticky="w")

    def pick_accent(self):
        c = colorchooser.askcolor(color=T["red"], title="Accent colour")[1]
        if c:
            self.set_cfg("accent", c, rebuild=True)

    def set_cfg(self, key, value, rebuild=False):
        self.cfg[key] = value
        self.save_cfg()
        if key == "show_fps" and hasattr(self, "fps_lbl"):
            self.fps_lbl.configure(text="")
        if rebuild:
            self.build_ui()

    def set_theme_choice(self, key):
        self.cfg["theme"] = key
        self.save_cfg()
        self.build_ui()

    def draw_settings(self):
        first, n = self.con.execute("SELECT MIN(ts), COUNT(*) FROM samples").fetchone()
        size = DB.stat().st_size / 1_048_576 if DB.exists() else 0
        self.data_info["history"].configure(text=(
            f"Saved in {DB.name}, next to the app.\n"
            f"Recording since {first.replace('T', ' ') if first else '-'}\n"
            f"{n:,} readings · {size:.1f} MB\n"
            "Each reading is saved the moment it is taken,\nso shutdowns lose nothing. The app never\nclears history."))
        self.data_info["strip"].configure(text=(
            "Closing this window keeps recording.\n"
            "Reopen it from the Start Menu or the widget.\n"
            "Quit stops recording until the next start."))
        s = self.sampler.latest
        gpu = (f"GPU: from AMD's driver, {s['gpu_temp']:.0f}°C now." if s.get("gpu_temp") is not None
               else "GPU: AMD's driver did not report a temperature.")
        cpu = (f"CPU: from LibreHardwareMonitor, {s['cpu_temp']:.0f}°C now." if s.get("cpu_temp") is not None
               else "CPU: a Ryzen's sensor needs a driver. Run\nLibreHardwareMonitor (free) as admin and\n"
                    "the CPU temperature shows up on its own.")
        self.data_info["temps"].configure(text=gpu + "\n" + cpu)

    def save(self):
        new = {}
        for key, e in self.entries.items():
            v = e.get().strip()
            try:
                new[key] = v if key in TEXT_KEYS else float(v)
            except ValueError:
                self.save_msg.configure(text=f"{LABELS[key]} needs a number.", fg=T["red"])
                e.focus_set()
                return
        if not 0 < new["psu_efficiency"] <= 1:
            self.save_msg.configure(text="PSU efficiency must be between 0 and 1, e.g. 0.85.", fg=T["red"])
            return
        if new["sample_seconds"] < 2:
            self.save_msg.configure(text="Sample every must be at least 2 seconds.", fg=T["red"])
            return
        if new["cycle_day"] != int(new["cycle_day"]) or not 1 <= new["cycle_day"] <= 31:
            self.save_msg.configure(text="Billing cycle day must be a whole number from 1 to 31.", fg=T["red"])
            return
        try:
            hh, mm = (int(x) for x in new["cycle_time"].split(":"))
            if not (0 <= hh < 24 and 0 <= mm < 60):
                raise ValueError
        except ValueError:
            self.save_msg.configure(text="Billing cycle time must look like 08:00 (24-hour).", fg=T["red"])
            return
        new["cycle_day"], new["cycle_time"] = int(new["cycle_day"]), f"{hh:02d}:{mm:02d}"
        self.cfg.update(new)  # the sampler reads the same dict
        self.save_cfg()
        self.save_msg.configure(text="Saved. New readings use these values; past ones stay as recorded.", fg=T["text2"])

    def toggle_autostart(self):
        off = HERE / ".no-autostart"  # remembers that you turned it off, so the .exe doesn't turn it back on
        if self.autostart.get():
            off.unlink(missing_ok=True)
            if FROZEN:
                shortcut(STARTUP, sys.executable)
            else:
                pythonw = Path(sys.executable).with_name("pythonw.exe")
                STARTUP.write_text(f'@start "" "{pythonw}" "{HERE / "app.py"}"\r\n')
        else:
            STARTUP.unlink(missing_ok=True)
            if FROZEN:
                off.touch()

    # ---- refresh (data, every 2 s) and frame (motion, at your frame rate) ----
    def draw_current(self):
        if self.page == "Dashboard":
            self.worker.ask("slow", self.job_slow, self.got_slow)
            self.worker.ask("fast", self.job_fast, self.got_fast)
            self.draw_dashboard_slow()
        elif self.page == "Calendar":
            self.draw_calendar()
        elif self.page == "History":
            self.draw_history()
        elif self.page == "Widget":
            self.paint_widget_preview()
        elif self.page == "Settings":
            self.draw_settings()

    def visible(self):
        return self.root.state() not in ("withdrawn", "iconic")

    def hot(self):
        s, t = self.sampler.latest, self.cfg["heavy_threshold"]
        hot = {p for p in ("cpu", "gpu") if s[p] >= t}
        return hot | ({"mains"} if hot else set())

    def refresh(self):
        s = self.sampler.latest
        hot = self.hot()
        self.worker.ask("fast", self.job_fast, self.got_fast)
        if self.tick % 30 == 0:
            self.worker.ask("anom", self.job_anom, self.got_anom)
        if self.tick % 5 == 0:
            self.worker.ask("slow", self.job_slow, self.got_slow)
        # While History is open: Bills every 30 s; Apps every 5 min (rebuilding its long list takes ~1 s)
        if self.page == "History" and self.tick % (150 if self.hist_view == "Apps" else 15) == 0 and self.visible():
            self.draw_history()
        if self.page == "Calendar" and self.tick % 15 == 0 and self.visible():
            self.draw_calendar()  # every 30 s while open, so today's cell and its sessions keep up
        if self.page == "Dashboard":
            if "now" in self.has:
                self.d_now.configure(text=f"{s['watts']:.0f} W", fg=T["red"] if hot else T["text"])
                self.d_now_sub.configure(text=f"CPU {s['cpu']:.0f}% · GPU {s['gpu']:.0f}% · "
                                              f"SCREENS {'ON' if s['screen_on'] else 'OFF'}")
            if "temps" in self.has:
                for k in ("cpu", "gpu"):
                    v = s.get(k + "_temp")
                    hotc = v is not None and v >= (85 if k == "cpu" else 80)
                    self.temp_lbl[k].configure(text=f"{v:.0f}°" if v is not None else "—",
                                               fg=T["red"] if hotc else T["text"])
                self.temp_sub["gpu"].configure(text="GPU")  # hotspot shows in the GPU detail panel
                self.temp_sub["cpu"].configure(text="CPU" if s.get("cpu_temp") is not None else "CPU · N/A")
            if "parts" in self.has:
                top = max(s["parts"].values()) or 1
                for p, row in self.part_rows.items():
                    w = s["parts"].get(p, 0)
                    row["live"].configure(text=f"{w:.0f} W", fg=T["red"] if p in hot else T["text"])
                    row["sub"].configure(text=self.part_subtitle(p, s).upper())
                    row["target"] = w / top
        if self.widget.win is not None:
            self.widget.update(self.widget_data())
        # The AIO screen gets the same widget, square to fill it, at 2x so the plugin only scales it down.
        publish(render(self.widget_data(), {**self.widget_opts(), "scale": 2, "square": True}, T))
        self.paint_widget_preview()

        if self.tick % 3 == 0 and self.cfg.get("theme") == "system" and windows_is_dark() != self.dark:
            self.build_ui()  # Windows switched light/dark
        elif self.visible() and self.page not in ("Dashboard", "Widget") and self.tick % 30 == 0:
            self.draw_current()
        self.tick += 1
        self.root.after(2000, self.refresh)

    def focused(self):
        """True when this window (or the widget) is the one in front."""
        fg = ctypes.windll.user32.GetForegroundWindow()
        mine = {int(self.root.wm_frame(), 16)}
        if self.widget.win is not None:
            mine.add(int(self.widget.win.wm_frame(), 16))
        return fg in mine

    def full_screen(self, on):
        """Borderless full screen on the monitor the window is on: no Windows title bar.
        Maximize lands here too; F11 or Esc goes back. Done with Win32 calls, as Tk's own
        full screen always picks the main monitor."""
        if on == bool(getattr(self, "fs", None)):
            return
        hwnd = int(self.root.wm_frame(), 16)
        u = ctypes.windll.user32
        GWL_STYLE, FRAME = -16, 0x00C00000 | 0x00040000  # WS_CAPTION | WS_THICKFRAME
        FLAGS = 0x0020 | 0x0040 | 0x0004  # SWP_FRAMECHANGED | SWP_SHOWWINDOW | SWP_NOZORDER
        mon = win32api.GetMonitorInfo(win32api.MonitorFromWindow(hwnd, 2))  # 2 = nearest
        if on:
            normal = win32gui.GetWindowPlacement(hwnd)[4]  # the un-maximized size
            self.fs = (normal[2] - normal[0], normal[3] - normal[1])
            if self.root.state() == "zoomed":
                self.root.state("normal")
            l, t, r, b = mon["Monitor"]
            u.SetWindowLongW(hwnd, GWL_STYLE, u.GetWindowLongW(hwnd, GWL_STYLE) & ~FRAME)
            u.SetWindowPos(hwnd, 0, l, t, r - l, b - t, FLAGS)
        else:
            w, h = self.fs
            l, t, r, b = mon["Work"]
            w, h = min(w, r - l), min(h, b - t)
            self.fs = None
            u.SetWindowLongW(hwnd, GWL_STYLE, u.GetWindowLongW(hwnd, GWL_STYLE) | FRAME)
            u.SetWindowPos(hwnd, 0, l + (r - l - w) // 2, t + (b - t - h) // 2, w, h, FLAGS)  # centred, same monitor
        self.moved_at = time.perf_counter()

    def on_move(self, e):
        if e.widget is self.root and self.root.state() == "zoomed":
            self.root.after_idle(lambda: self.full_screen(True))  # the maximize button opens full screen
        if e.widget is self.root:
            pos = (e.x, e.y)
            if self.win_pos and pos != self.win_pos:
                self.moved_at = time.perf_counter()
            self.win_pos = pos

    def frame(self):
        t0 = time.perf_counter()
        # Hold the 3D and chart while a window is being dragged, so the drag stays smooth.
        if t0 - max(self.moved_at, self.widget.moved_at) < 0.3:
            self.last_frame = t0
            self.root.after(30, self.frame)
            return
        dt = min(t0 - self.last_frame, 0.25)
        self.last_frame = t0
        self.worker.poll()
        if self.visible() and self.page == "Dashboard":
            s = self.sampler.latest
            if "setup" in self.has:
                self.scene.draw(s["parts"], self.hot(), s["watts"], s["screen_on"], max(s["cpu"], s["gpu"]), dt=dt)
            if "parts" in self.has:
                for p, row in self.part_rows.items():
                    row["shown"] = ease_dt(row["shown"], row["target"], dt)
                    if abs(row["shown"] - row["drawn"]) < 0.002:
                        continue
                    row["drawn"] = row["shown"]
                    bar, w = row["bar"], row["bar"].winfo_width()
                    bar.delete("all")
                    bar.create_rectangle(0, 0, w, 6, fill=T["track"], outline="")
                    bar.create_rectangle(0, 0, w * row["shown"], 6, fill=row["ink"], outline="")
            if "compare" in self.has and self.compare_tab == "Gaming vs idle":
                self.paint_split(dt)
            if "trace" in self.has:
                self.chart_live.draw(s["watts"], dt)
            ms = (time.perf_counter() - t0) * 1000
            self.frame_ms = (self.frame_ms + [(ms, dt)])[-60:]
            self._fps_n = getattr(self, "_fps_n", 0) + 1
            if self.cfg.get("show_fps") and "setup" in self.has and self._fps_n % 15 == 0:
                avg_dt = sum(d for _, d in self.frame_ms) / len(self.frame_ms)
                avg_ms = sum(m for m, _ in self.frame_ms) / len(self.frame_ms)
                self.fps_lbl.configure(text=f"{1 / max(avg_dt, 1e-3):.0f} FPS · {avg_ms:.1f} MS")
            fps = self.cfg.get("fps", 60)
            if not self.focused():
                fps = min(fps or 30, 30)  # in the background (a game, a browser): keep moving, but lightly
            if fps:  # pace by deadline, so timer rounding doesn't add up frame after frame
                self.next_frame = max(getattr(self, "next_frame", t0) + 1 / fps, t0)
                delay = max(1, int((self.next_frame - time.perf_counter()) * 1000))
            else:
                delay = 1
        else:
            delay = 200
        self.root.after(delay, self.frame)

    def show(self):
        self.root.deiconify()
        self.root.lift()
        self.root.focus_force()
        self.draw_current()

    def quit(self):
        self.sampler.stop_event.set()
        self.root.destroy()


if __name__ == "__main__" and "--train" in sys.argv:
    # Training process started by App.train_now: no window, low priority, output to model/train.log.
    arg = lambda k, d: Path(sys.argv[sys.argv.index(k) + 1]) if k in sys.argv else d
    DB, MODEL_DIR = arg("--db", DB), arg("--model", MODEL_DIR)
    MODEL_DIR.mkdir(exist_ok=True)
    os.environ.setdefault("TF_CPP_MIN_LOG_LEVEL", "2")
    log = open(MODEL_DIR / "train.log", "a", encoding="utf-8", buffering=1)
    sys.stdout = sys.stderr = log  # a windowed exe has no console to print to
    print(f"--- training {datetime.now():%Y-%m-%d %H:%M}")
    try:
        anomaly.train(connect(DB), MODEL_DIR, log=print)
        print("done")
    except Exception as e:
        import traceback
        traceback.print_exc()
        anomaly.status(MODEL_DIR, state="error", step=str(e)[:200])
    sys.exit()

if __name__ == "__main__":
    ctypes.windll.shcore.SetProcessDpiAwareness(1)  # real pixel coordinates for the taskbar
    # Its own taskbar identity, so Windows shows the duck instead of grouping it under Python.
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)
    # Only one copy may run, or every reading would be counted twice.
    mutex = win32event.CreateMutex(None, False, "PCPowerMonitor.SingleInstance")
    if win32api.GetLastError() == winerror.ERROR_ALREADY_EXISTS:
        # Already running: ask that copy to show its window instead of starting a second one.
        win32event.SetEvent(win32event.CreateEvent(None, False, False, SHOW_EVENT))
        sys.exit()
    if FROZEN:
        try:
            install()
        except Exception:
            pass  # shortcuts are a convenience; tracking must start regardless
    App().root.mainloop()
