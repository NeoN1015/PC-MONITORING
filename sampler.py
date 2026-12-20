"""Background sampling of CPU/GPU load and screen state into SQLite.

Every sample is committed to usage.db right away, so nothing is lost on shutdown
and nothing is ever deleted by the app.
"""
import ctypes
import json
import re
import sqlite3
import subprocess
import threading
import time
from datetime import datetime, timedelta

import psutil
import win32pdh

from power import PARTS, breakdown

GPU_COUNTER = r"\GPU Engine(*engtype_3D)\Utilization Percentage"
PROC_COUNTER = r"\Process V2(*)\% Processor Time"  # instances are 'name:pid', unique per process


def connect(db_path):
    con = sqlite3.connect(db_path, timeout=60)  # long enough to sit out add_app_hours' one-time fill
    con.execute("""CREATE TABLE IF NOT EXISTS samples (
        ts TEXT NOT NULL,       -- local time, ISO format
        secs REAL NOT NULL,     -- seconds this sample covers
        cpu REAL NOT NULL,
        gpu REAL NOT NULL,
        screen_on INTEGER NOT NULL,
        watts REAL NOT NULL)""")
    # Older databases lack the newer columns; add them without touching old rows.
    have = {r[1] for r in con.execute("PRAGMA table_info(samples)")}
    for p in PARTS:
        if f"{p}_w" not in have:
            add_column(con, "samples", f"{p}_w REAL NOT NULL DEFAULT 0")
    for col, kind in (("extra", "TEXT"), ("cpu_temp", "REAL"), ("gpu_temp", "REAL")):
        if col not in have:
            add_column(con, "samples", f"{col} {kind}")
    con.execute("CREATE INDEX IF NOT EXISTS samples_ts ON samples(ts)")
    # Per-app use, like a phone's Digital Wellbeing: time in front and the estimated energy it caused.
    con.execute("""CREATE TABLE IF NOT EXISTS app_usage (
        ts TEXT NOT NULL, app TEXT NOT NULL,
        fg_secs REAL NOT NULL,  -- seconds it was the app in front while the screen was on
        cpu_wh REAL NOT NULL, gpu_wh REAL NOT NULL)""")
    if "open_secs" not in {r[1] for r in con.execute("PRAGMA table_info(app_usage)")}:
        # seconds it had a window open (minimized or behind others too); older rows read 0
        add_column(con, "app_usage", "open_secs REAL NOT NULL DEFAULT 0")
    con.execute("CREATE INDEX IF NOT EXISTS app_usage_ts ON app_usage(ts)")
    con.execute("CREATE TABLE IF NOT EXISTS app_info (app TEXT PRIMARY KEY, path TEXT, title TEXT)")
    # Anomalies found by anomaly.py (point, collective, schedule) and crashes from the Windows event log.
    con.execute("""CREATE TABLE IF NOT EXISTS anomalies (
        ts TEXT NOT NULL, end_ts TEXT NOT NULL, kind TEXT NOT NULL, score REAL NOT NULL, detail TEXT NOT NULL,
        UNIQUE (ts, kind))""")
    con.commit()
    add_app_hours(con)
    return con


def add_app_hours(con):
    """app_usage summed per hour and app, so History > Apps reads thousands of rows, not millions.

    A trigger keeps it in step with app_usage. Table, first fill and trigger appear in one transaction, so
    no thread can see it half filled; the raw rows are only read.
    """
    made = "SELECT 1 FROM sqlite_master WHERE type = 'trigger' AND name = 'app_hours_add'"
    if con.execute(made).fetchone():
        return
    con.execute("BEGIN IMMEDIATE")  # the other threads opening the database wait here
    try:
        if not con.execute(made).fetchone():
            con.execute("""CREATE TABLE app_hours (
                ts TEXT NOT NULL, app TEXT NOT NULL,  -- ts = the hour, 'YYYY-MM-DDTHH'
                fg_secs REAL NOT NULL, cpu_wh REAL NOT NULL, gpu_wh REAL NOT NULL, open_secs REAL NOT NULL,
                PRIMARY KEY (ts, app)) WITHOUT ROWID""")
            con.execute("""INSERT INTO app_hours SELECT substr(ts,1,13), app, SUM(fg_secs), SUM(cpu_wh), SUM(gpu_wh),
                           SUM(open_secs) FROM app_usage GROUP BY 1, 2""")
            con.execute("""CREATE TRIGGER app_hours_add AFTER INSERT ON app_usage BEGIN
                INSERT INTO app_hours VALUES (substr(NEW.ts,1,13), NEW.app, NEW.fg_secs, NEW.cpu_wh, NEW.gpu_wh,
                                              NEW.open_secs)
                ON CONFLICT (ts, app) DO UPDATE SET fg_secs = fg_secs + excluded.fg_secs,
                    cpu_wh = cpu_wh + excluded.cpu_wh, gpu_wh = gpu_wh + excluded.gpu_wh,
                    open_secs = open_secs + excluded.open_secs;
                END""")
        con.commit()
    except BaseException:
        con.rollback()
        raise


def add_column(con, table, spec):
    """Add a column, unless another thread opening the database at the same moment just did."""
    try:
        con.execute(f"ALTER TABLE {table} ADD COLUMN {spec}")
    except sqlite3.OperationalError as e:
        if "duplicate column" not in str(e):
            raise


class Counters:
    """One long-lived counter query: every read covers the whole time since the last one."""

    def __init__(self):
        self.q = win32pdh.OpenQuery()
        self.gpu = win32pdh.AddCounter(self.q, GPU_COUNTER)
        try:
            self.proc = win32pdh.AddCounter(self.q, PROC_COUNTER)
        except win32pdh.error:
            self.proc = None  # Windows 10 before 21H2 has no Process V2
        win32pdh.CollectQueryData(self.q)

    def _array(self, c):
        try:
            return win32pdh.GetFormattedCounterArray(c, win32pdh.PDH_FMT_DOUBLE | win32pdh.PDH_FMT_NOCAP100)
        except win32pdh.error:
            return {}

    def read(self):
        """(GPU 3D use %, {pid: GPU %}, {pid: (name, CPU share)})"""
        try:
            win32pdh.CollectQueryData(self.q)
        except win32pdh.error:
            return 0.0, {}, {}
        by_pid = {}
        for inst, v in self._array(self.gpu).items():
            m = re.match(r"pid_(\d+)_", inst)
            if m:
                by_pid[int(m.group(1))] = by_pid.get(int(m.group(1)), 0) + v
        procs = {}
        if self.proc:
            raw = {}
            for inst, v in self._array(self.proc).items():
                name, _, pid = inst.rpartition(":")
                if name and name not in ("Idle", "_Total") and pid.isdigit():
                    raw[int(pid)] = (name, v)
            total = sum(v for _, v in raw.values()) or 1
            procs = {pid: (name, v / total) for pid, (name, v) in raw.items()}
        return min(sum(by_pid.values()), 100.0), by_pid, procs


def gpu_load():
    """Sum of 3D engine use across all processes, the same number as Task Manager's 3D graph (1 s sample)."""
    c = Counters()
    time.sleep(1)
    return c.read()[0]


def foreground_pid():
    """The process of the window in front."""
    import win32gui
    hwnd = win32gui.GetForegroundWindow()
    return window_pid(hwnd) if hwnd else None


def open_pids():
    """Processes with a window on the taskbar: visible, titled, not a tool window, not hidden by Windows."""
    import win32con
    import win32gui
    cloaked = ctypes.c_int()
    found = set()

    def each(h, _):
        if not win32gui.IsWindowVisible(h) or not win32gui.GetWindowText(h):
            return
        if win32gui.GetWindowLong(h, win32con.GWL_EXSTYLE) & win32con.WS_EX_TOOLWINDOW:
            return
        ctypes.windll.dwmapi.DwmGetWindowAttribute(h, 14, ctypes.byref(cloaked), 4)  # 14 = DWMWA_CLOAKED
        if not cloaked.value:
            found.add(window_pid(h))
    win32gui.EnumWindows(each, None)
    return found


def window_pid(hwnd):
    """A window's process. UWP apps sit inside ApplicationFrameHost: use the app inside."""
    import win32gui
    import win32process
    pid = win32process.GetWindowThreadProcessId(hwnd)[1]
    try:
        if psutil.Process(pid).name().lower() == "applicationframehost.exe":
            found = []
            win32gui.EnumChildWindows(hwnd, lambda h, _: found.append(win32process.GetWindowThreadProcessId(h)[1]), None)
            pid = next((p for p in found if p != pid), pid)
    except (psutil.Error, OSError):
        pass
    return pid


def app_title(path):
    """The program's own name from its file ('Google Chrome'), or None."""
    import win32api
    try:
        lang, cp = win32api.GetFileVersionInfo(path, "\\VarFileInfo\\Translation")[0]
        return win32api.GetFileVersionInfo(path, f"\\StringFileInfo\\{lang:04x}{cp:04x}\\FileDescription") or None
    except Exception:
        return None


def attribute(procs, gpu_by_pid, fg_pid, fg_secs, cpu_dyn_w, gpu_dyn_w, secs, keep=15, open_pids=()):
    """Split this sample's CPU and GPU energy above idle between apps by their share of use.

    Returns {app: [fg_secs, cpu_wh, gpu_wh, open_secs]}: the top `keep` apps by energy, every app with a
    window open, and the rest as 'Other'.
    """
    names = {pid: name for pid, (name, _) in procs.items()}
    out = {}
    for pid, (name, share) in procs.items():
        if share:
            out.setdefault(name, [0.0] * 4)[1] += cpu_dyn_w * share * secs / 3600
    gtotal = sum(gpu_by_pid.values())
    for pid, v in gpu_by_pid.items():
        if gtotal:  # a process that ended mid-sample has no name: its share goes to Other, not lost
            out.setdefault(names.get(pid, "Other"), [0.0] * 4)[2] += gpu_dyn_w * v / gtotal * secs / 3600
    if fg_pid in names and fg_secs:
        out.setdefault(names[fg_pid], [0.0] * 4)[0] += fg_secs
    for name in {names[p] for p in open_pids if p in names}:  # one app with three windows is open once
        out.setdefault(name, [0.0] * 4)[3] = secs
    ranked = sorted(out.items(), key=lambda kv: (kv[1][0] > 0 or kv[1][3] > 0, kv[1][1] + kv[1][2]), reverse=True)
    top = {k: v for i, (k, v) in enumerate(ranked) if i < keep or v[3]}  # open apps are never folded into Other
    for name, v in ranked:
        if name not in top:
            o = top.setdefault("Other", [0.0] * 4)
            for i in range(3):
                o[i] += v[i]
    return {k: v for k, v in top.items() if v[0] or v[3] or v[1] + v[2] > 1e-7}


class LASTINPUTINFO(ctypes.Structure):
    _fields_ = [("cbSize", ctypes.c_uint), ("dwTime", ctypes.c_uint)]


def idle_seconds():
    info = LASTINPUTINFO(ctypes.sizeof(LASTINPUTINFO))
    ctypes.windll.user32.GetLastInputInfo(ctypes.byref(info))
    return (ctypes.windll.kernel32.GetTickCount() - info.dwTime) / 1000


def display_timeout_seconds():
    """The 'turn off display after' setting while plugged in. 0 means never."""
    try:
        out = subprocess.run(["powercfg", "/q", "SCHEME_CURRENT", "SUB_VIDEO", "VIDEOIDLE"],
                             capture_output=True, text=True, creationflags=subprocess.CREATE_NO_WINDOW).stdout
        # First index is AC, second is DC; the label text depends on the Windows language.
        values = re.findall(r":\s*0x([0-9a-fA-F]+)\s*$", out, re.MULTILINE)
        return int(values[-2], 16)
    except (OSError, IndexError, ValueError):
        return 600


def repair_parts(con, cfg):
    """Fill in the part columns of readings saved before those columns existed (they read 0).
    A row is only filled when the rebuilt parts add up to its stored total, so a row recorded
    with different settings is left alone. Returns how many rows were filled."""
    cols = [f"{p}_w" for p in PARTS]
    rows = con.execute(f"SELECT rowid, cpu, gpu, screen_on, watts FROM samples "
                       f"WHERE watts > 0 AND {' + '.join(cols)} = 0 AND extra IS NULL").fetchall()
    fixed = []
    for rid, cpu, gpu, scr, watts in rows:
        b = breakdown(cfg, cpu, gpu, bool(scr))
        if not any(k.startswith("x:") for k in b) and abs(sum(b.values()) - watts) < 1e-6:
            fixed.append([b[p] for p in PARTS] + [rid])
    con.executemany(f"UPDATE samples SET {', '.join(c + '=?' for c in cols)} WHERE rowid=?", fixed)
    con.commit()
    return len(fixed)


class Sampler(threading.Thread):
    def __init__(self, cfg, db_path):
        super().__init__(daemon=True)
        self.cfg = cfg  # shared dict; the Settings tab edits it in place
        self.db_path = db_path
        self.latest = {"cpu": 0.0, "gpu": 0.0, "screen_on": True, "watts": 0.0,
                       "parts": dict.fromkeys(PARTS, 0.0), "cpu_temp": None, "gpu_temp": None, "gpu_hotspot": None}
        self.stop_event = threading.Event()

    def run(self):
        from temps import Temps
        con = connect(self.db_path)
        repair_parts(con, self.cfg)
        timeout = display_timeout_seconds()
        counters = Counters()
        temps = Temps()
        known = {r[0] for r in con.execute("SELECT app FROM app_info")}
        psutil.cpu_percent()  # first call always returns 0
        last = time.monotonic()
        self.stop_event.wait(1)
        n = 0
        while not self.stop_event.is_set():
            gpu, gpu_by_pid, procs = counters.read()
            cpu = psutil.cpu_percent()
            # shortcut: a video with no mouse/keyboard input counts as screen off;
            # upgrade to RegisterPowerSettingNotification(GUID_CONSOLE_DISPLAY_STATE) if that matters.
            screen_on = timeout == 0 or idle_seconds() < timeout
            parts = breakdown(self.cfg, cpu, gpu, screen_on)
            watts = sum(parts.values())
            t = temps.read()

            now = time.monotonic()
            step = self.cfg["sample_seconds"]
            # A long gap means the PC slept; don't count that time as uptime.
            secs = min(now - last, step * 3)
            last = now
            ts = datetime.now().isoformat(timespec="seconds")
            extra = {k: v for k, v in parts.items() if k.startswith("x:")}
            con.execute(f"INSERT INTO samples (ts, secs, cpu, gpu, screen_on, watts, "
                        f"{', '.join(p + '_w' for p in PARTS)}, extra, cpu_temp, gpu_temp) "
                        f"VALUES ({', '.join('?' * (9 + len(PARTS)))})",
                        (ts, secs, cpu, gpu, int(screen_on), watts, *(parts[p] for p in PARTS),
                         json.dumps(extra) if extra else None, t["cpu_temp"], t["gpu_temp"]))

            # Which apps were in front, and which made the CPU and GPU work.
            try:
                fg = foreground_pid()
            except Exception:
                fg = None
            try:
                opened = open_pids()
            except Exception:
                opened = set()
            apps = attribute(procs, gpu_by_pid, fg, secs if screen_on else 0,
                             max(parts["cpu"] - self.cfg["cpu_idle_w"], 0), max(parts["gpu"] - self.cfg["gpu_idle_w"], 0),
                             secs, open_pids=opened)
            con.executemany("INSERT INTO app_usage (ts, app, fg_secs, cpu_wh, gpu_wh, open_secs) VALUES (?, ?, ?, ?, ?, ?)",
                            [(ts, a, *v) for a, v in apps.items()])
            for pid, (name, _) in procs.items():
                if name in apps and name not in known:
                    known.add(name)
                    try:
                        path = psutil.Process(pid).exe()
                    except (psutil.Error, OSError):
                        path = None
                    con.execute("INSERT OR REPLACE INTO app_info VALUES (?, ?, ?)",
                                (name, path, app_title(path) if path else None))
            con.commit()
            self.latest = {"cpu": cpu, "gpu": gpu, "screen_on": screen_on, "watts": watts, "parts": parts,
                           "fg": next((procs[fg][0] for _ in [0] if fg in procs), None)} | t

            n += 1
            if n % 60 == 0:
                timeout = display_timeout_seconds()  # pick up changes to the power plan
            self.stop_event.wait(max(step - (time.monotonic() - now), 0.5))
        con.close()


def totals(con, threshold, start, end="9999", keylen=None):
    """Sums for samples with start <= ts < end (ISO strings).

    Each row: key, uptime s, screen s, heavy s, kWh, kWh per part in PARTS order, then heavy-load kWh.
    keylen groups by a ts prefix: 7 = month, 10 = day, 13 = hour. None = one row for the whole range.
    """
    key = f"substr(ts,1,{keylen})" if keylen else "'all'"
    parts = ", ".join(f"SUM({p}_w * secs) / 3600000.0" for p in PARTS)
    heavy = "(cpu >= ? OR gpu >= ?)"
    sql = f"""SELECT {key} AS k, COALESCE(SUM(secs),0), COALESCE(SUM(secs * screen_on),0),
                     COALESCE(SUM(CASE WHEN {heavy} THEN secs ELSE 0 END),0),
                     COALESCE(SUM(watts * secs) / 3600000.0,0), {parts},
                     COALESCE(SUM(CASE WHEN {heavy} THEN watts * secs ELSE 0 END) / 3600000.0,0)
              FROM samples WHERE ts >= ? AND ts < ? GROUP BY k ORDER BY k"""
    args = (threshold,) * 4 + (start, end)
    return [tuple(x or 0 for x in r) for r in con.execute(sql, args)]


def recent(con, since):
    return con.execute("SELECT ts, watts, cpu, gpu FROM samples WHERE ts >= ? ORDER BY ts", (since,)).fetchall()


def sessions(con, start, end, threshold, gap=300):
    """Each stretch of readings with no break longer than `gap` seconds: one power-on to shutdown (or sleep).

    Returns dicts: start, end (datetime), secs, kwh, peak (W), heavy and screen (s), parts (kWh per PARTS).
    """
    cols = ", ".join(f"{p}_w" for p in PARTS)
    out = []
    for ts, secs, watts, cpu, gpu, scr, *pw in con.execute(
            f"SELECT ts, secs, watts, cpu, gpu, screen_on, {cols} FROM samples WHERE ts >= ? AND ts < ? ORDER BY ts",
            (start, end)):
        t = datetime.fromisoformat(ts)
        if not out or (t - out[-1]["end"]).total_seconds() > gap:
            out.append(dict(start=t - timedelta(seconds=secs), end=t, secs=0.0, kwh=0.0, peak=0.0, heavy=0.0,
                            screen=0.0, parts=[0.0] * len(PARTS)))
        s = out[-1]
        s["end"] = t
        s["secs"] += secs
        s["kwh"] += watts * secs / 3_600_000
        s["peak"] = max(s["peak"], watts)
        s["heavy"] += secs if max(cpu, gpu) >= threshold else 0
        s["screen"] += secs if scr else 0
        for i, w in enumerate(pw):
            s["parts"][i] += w * secs / 3_600_000
    return out


def session_starts(con, start, end, gap=300):
    """Sessions started per day {'YYYY-MM-DD': n}, found in SQL so a whole month stays fast."""
    sql = """SELECT substr(ts,1,10), COUNT(*) FROM (
                 SELECT ts, (julianday(ts) - julianday(LAG(ts) OVER (ORDER BY ts))) * 86400 AS g
                 FROM samples WHERE ts >= ? AND ts < ?)
             WHERE g IS NULL OR g > ? GROUP BY 1"""
    return dict(con.execute(sql, (start, end, gap)).fetchall())


def extra_totals(con, start, end):
    """kWh per custom part ('x:<id>') for start <= ts < end."""
    return dict(con.execute("""SELECT j.key, SUM(j.value * secs) / 3600000.0 FROM samples, json_each(samples.extra) j
                               WHERE ts >= ? AND ts < ? AND extra IS NOT NULL GROUP BY j.key""", (start, end)))


def app_source(start, end):
    """(table, start, end) for a range: hourly sums when it starts and ends on the hour, else the raw rows."""
    # shortcut: a billing cycle that starts at e.g. 08:30 reads raw rows (slow); split off its edges if used
    if all(t[13:] in ("", ":00:00") for t in (start, end)):
        return "app_hours", start[:13], end[:13]
    return "app_usage", start, end


def app_totals(con, start, end, order="energy", limit=50):
    """[(app, title, path, front secs, kWh, open secs)] for start <= ts < end, most used first."""
    table, start, end = app_source(start, end)
    key = {"time": "4", "open": "6"}.get(order, "5")  # columns: app, title, path, front secs, kWh, open secs
    return con.execute(f"""SELECT u.app, i.title, i.path, SUM(fg_secs), SUM(cpu_wh + gpu_wh) / 1000.0, SUM(open_secs)
                           FROM {table} u LEFT JOIN app_info i ON i.app = u.app
                           WHERE ts >= ? AND ts < ? GROUP BY u.app ORDER BY {key} DESC LIMIT ?""",
                       (start, end, limit)).fetchall()


def screen_time(con, start, end, keylen):
    """Seconds with an app in front, grouped by a ts prefix (10 = day, 13 = hour); optionally per app."""
    table, start, end = app_source(start, end)
    return dict(con.execute(f"SELECT substr(ts,1,{keylen}), SUM(fg_secs) FROM {table} WHERE ts >= ? AND ts < ? "
                            f"GROUP BY 1", (start, end)))


def app_daily(con, app, start, end, keylen=10):
    """{prefix: (front secs, kWh)} for one app."""
    table, start, end = app_source(start, end)
    return {k: (s, e) for k, s, e in con.execute(
        f"SELECT substr(ts,1,{keylen}), SUM(fg_secs), SUM(cpu_wh + gpu_wh) / 1000.0 FROM {table} "
        f"WHERE app = ? AND ts >= ? AND ts < ? GROUP BY 1", (app, start, end))}
