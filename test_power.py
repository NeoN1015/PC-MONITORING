from power import breakdown, component_watts, total_watts, kwh, cost

cfg = {"cpu_idle_w": 20, "cpu_max_w": 120, "gpu_idle_w": 10, "gpu_max_w": 210,
       "other_w": 30, "monitor_w": 25, "psu_efficiency": 0.8}

assert component_watts(20, 120, 0) == 20
assert component_watts(20, 120, 50) == 70
assert component_watts(20, 120, 100) == 120
assert component_watts(20, 120, 150) == 120  # load is capped at 100%
assert component_watts(20, 120, -5) == 20

# idle: (20 + 10 + 30) / 0.8 = 75, plus 25 for the monitor
assert total_watts(cfg, 0, 0, True) == 100
assert total_watts(cfg, 0, 0, False) == 75
# full load: (120 + 210 + 30) / 0.8 = 450
assert total_watts(cfg, 100, 100, False) == 450

b = breakdown(cfg, 0, 0, True)
assert b == {"cpu": 20, "gpu": 10, "base": 30, "monitor": 25, "psu_loss": 15}
assert breakdown(cfg, 0, 0, False)["monitor"] == 0

assert kwh(1000, 3600) == 1
assert abs(kwh(450, 2 * 3600) - 0.9) < 1e-9
assert cost(2, 12.5) == 25

print("all power tests passed")

# The smoothed trace passes through every reading and never goes below zero.
import numpy as np
from app import smooth
x, y = [0, 1, 2, 3, 4], [100, 300, 100, 0, 120]
sx, sy = smooth(x, y)
for xi, yi in zip(x, y):
    assert abs(np.interp(xi, sx, sy) - yi) < 1e-6
assert sy.min() >= 0 and sx[0] == 0 and sx[-1] == 4
print("smooth curve tests passed")

# Billing cycles start on the chosen day and time every month.
from datetime import datetime as dt
from power import cycle_bounds
assert cycle_bounds(15, "08:00", dt(2026, 12, 16, 9)) == (dt(2026, 12, 15, 8), dt(2027, 1, 15, 8))
assert cycle_bounds(15, "08:00", dt(2026, 12, 15, 7)) == (dt(2026, 11, 15, 8), dt(2026, 12, 15, 8))
assert cycle_bounds(31, "00:00", dt(2027, 2, 10)) == (dt(2027, 1, 31), dt(2027, 2, 28))
assert cycle_bounds(31, "00:00", dt(2027, 3, 5)) == (dt(2027, 2, 28), dt(2027, 3, 31))
assert cycle_bounds(1, "00:00", dt(2027, 1, 1)) == (dt(2027, 1, 1), dt(2027, 2, 1))
print("billing cycle tests passed")

# A break longer than 5 minutes starts a new session.
import sqlite3
from sampler import connect, sessions
con = connect(":memory:")
rows = [("2026-12-16T09:00:05", 5, 10, 0, 1, 100), ("2026-12-16T09:00:10", 5, 80, 0, 1, 300),
        ("2026-12-16T13:00:05", 5, 10, 0, 0, 100)]
con.executemany("INSERT INTO samples (ts, secs, cpu, gpu, screen_on, watts) VALUES (?,?,?,?,?,?)", rows)
ss = sessions(con, "2026-12-16", "2026-12-17", 50)
assert len(ss) == 2 and ss[0]["start"] == dt(2026, 12, 16, 9) and ss[0]["secs"] == 10
assert abs(ss[0]["kwh"] - 2000 / 3_600_000) < 1e-12 and ss[0]["peak"] == 300 and ss[0]["heavy"] == 5
assert ss[1]["screen"] == 0
print("session tests passed")
from sampler import session_starts
assert session_starts(con, "2026-12-16", "2026-12-17") == {"2026-12-16": 2}
print("session count tests passed")


# ---- custom parts, app usage, 3D picking, easing, incremental sessions ----
import json as _json
import math as _math
import sqlite3 as _sqlite3

from power import breakdown as _bd
from sampler import attribute, connect as _connect, extra_totals, sessions as _sessions

cfg2 = {"cpu_idle_w": 20, "cpu_max_w": 105, "gpu_idle_w": 15, "gpu_max_w": 200, "other_w": 35, "monitor_w": 25,
        "psu_efficiency": 0.8, "heavy_threshold": 50,
        "extra_parts": [{"id": "fan", "name": "Fan", "watts": 4, "when": "pc", "psu": True},
                        {"id": "spk", "name": "Speakers", "watts": 8, "when": "screen"},
                        {"id": "rgb", "name": "RGB", "watts": 10, "when": "heavy"},
                        {"id": "old", "name": "Gone", "watts": 99, "hidden": True}]}
b = _bd(cfg2, 0, 0, False)
assert b["x:fan"] == 4 and b["x:spk"] == 0 and b["x:rgb"] == 0 and "x:old" not in b
assert abs(b["psu_loss"] - (20 + 15 + 35 + 4) * 0.25) < 1e-9  # the in-case fan passes through the PSU
b = _bd(cfg2, 80, 0, True)
assert b["x:spk"] == 8 and b["x:rgb"] == 10

con = _connect(":memory:")
for ts, extra in (("2026-01-01T10:00:00", {"x:spk": 8}), ("2026-01-01T10:00:05", {"x:spk": 8, "x:fan": 4})):
    con.execute("INSERT INTO samples (ts, secs, cpu, gpu, screen_on, watts, extra) VALUES (?, 3600, 0, 0, 1, 0, ?)",
                (ts, _json.dumps(extra)))
t = extra_totals(con, "2026-01-01", "2026-01-02")
assert abs(t["x:spk"] - 0.016) < 1e-9 and abs(t["x:fan"] - 0.004) < 1e-9

# Per-app energy adds up to the CPU and GPU watts above idle; the app in front gets the screen time.
procs = {1: ("game", 0.6), 2: ("chrome", 0.3), 3: ("chrome", 0.1)}
out = attribute(procs, {1: 90.0, 2: 10.0}, 1, 5, 40.0, 100.0, 3600)
assert abs(sum(v[1] for v in out.values()) - 40.0) < 1e-9 and abs(sum(v[2] for v in out.values()) - 100.0) < 1e-9
assert abs(out["chrome"][1] - 16.0) < 1e-9 and out["game"][0] == 5 and out["chrome"][0] == 0
many = {i: (f"app{i}", 1 / 30) for i in range(30)}
out = attribute(many, {}, None, 0, 30.0, 0, 3600, keep=15)
assert len(out) == 16 and abs(sum(v[1] for v in out.values()) - 30.0) < 1e-9
print("custom part and app usage tests passed")

# 3D: a click maps back to the same spot on the desk; point-in-polygon picking.
import tkinter as _tk
from scene3d import Scene, inside
_r = _tk.Tk()
_r.withdraw()
_cv = _tk.Canvas(_r, width=800, height=400)
sc = Scene(_cv, {"page": "#000000"})
sc.c, sc.s, sc.cp, sc.sp = _math.cos(-0.5), _math.sin(-0.5), _math.cos(0.58), _math.sin(0.58)
sc.k, sc.cx, sc.cy, sc.C, sc.F, sc.Zd = 1.1, 400, 220, (380, 200), (330, 180), 1.7
for x, y in ((0, 0), (120, -80), (-250, 40)):
    X, Y, _ = sc.project(x, y, 0)
    ux, uy = sc.unproject(X, Y)
    assert abs(ux - x) < 1e-6 and abs(uy - y) < 1e-6
_r.destroy()
sq = [0, 0, 10, 0, 10, 10, 0, 10]
assert inside(5, 5, sq) and not inside(15, 5, sq) and not inside(5, -1, sq)
print("3D picking tests passed")

# Easing is frame-rate independent: one second at 30 fps lands where one second at 144 fps does.
from app import ease_dt
a30, a144 = 0.0, 0.0
for _ in range(30):
    a30 = ease_dt(a30, 1.0, 1 / 30)
for _ in range(144):
    a144 = ease_dt(a144, 1.0, 1 / 144)
assert abs(a30 - a144) < 1e-6
print("easing tests passed")

# The incremental session tracker agrees with a full read.
from datetime import datetime as _dt
from worker import SessionTracker
con = _connect(":memory:")
rows = [("2026-01-01T10:00:00", 5), ("2026-01-01T10:00:05", 5), ("2026-01-01T10:20:00", 5), ("2026-01-01T10:20:05", 5)]
tr = SessionTracker()
now = _dt(2026, 1, 1, 10, 20, 30)
for i, (ts, secs) in enumerate(rows):
    con.execute("INSERT INTO samples (ts, secs, cpu, gpu, screen_on, watts, cpu_w) VALUES (?, ?, 0, 0, 1, 100, 10)",
                (ts, secs))
    cur = tr.update(con, 50, now)
full = _sessions(con, "2026-01-01", "9999", 50)[-1]
assert cur["secs"] == full["secs"] == 10 and abs(cur["kwh"] - full["kwh"]) < 1e-12
print("session tracker tests passed")

# The Apps list sorts by time in front or by energy, not by name.
from sampler import app_totals
con = _connect(":memory:")
con.executemany("INSERT INTO app_usage (ts, app, fg_secs, cpu_wh, gpu_wh) VALUES (?, ?, ?, ?, ?)", [
    ("2026-01-01T10:00:00", "aaa", 10, 900, 0),     # little time, most energy
    ("2026-01-01T10:00:00", "zzz", 500, 1, 0),      # most time, little energy
    ("2026-01-01T10:00:00", "mmm", 100, 50, 50)])
con.executemany("INSERT INTO app_info VALUES (?, ?, ?)", [("aaa", "C:/a.exe", "Zeta"), ("zzz", None, "Alpha")])
assert [r[0] for r in app_totals(con, "2026", "2027", order="time")] == ["zzz", "mmm", "aaa"]
assert [r[0] for r in app_totals(con, "2026", "2027", order="energy")] == ["aaa", "mmm", "zzz"]
con.execute("INSERT INTO app_usage (ts, app, fg_secs, cpu_wh, gpu_wh, open_secs) VALUES ('2026-01-01T11', 'aaa', 0, 0, 0, 9000)")
assert app_totals(con, "2026", "2027", order="open")[0][0] == "aaa"
print("app ranking tests passed")

# Open time: an app with windows open gets the reading's seconds once, even minimized or with 2 windows,
# and is never folded into Other however many apps there are.
many = {i: (f"app{i}", 1 / 30) for i in range(30)}
many[99] = ("discord", 0.0)
many[98] = ("discord", 0.0)
out = attribute(many, {}, None, 0, 30.0, 0, 5, keep=15, open_pids={98, 99})
assert out["discord"][3] == 5 and out["discord"][0] == 0 and abs(sum(v[1] for v in out.values()) - 30.0 * 5 / 3600) < 1e-9
print("open time tests passed")

# GPU energy is never lost: a GPU user with no CPU share, or one that has exited, is still counted.
out = attribute({1: ("game", 1.0), 2: ("dwm", 0.0)}, {2: 30.0, 9: 10.0, 1: 60.0}, None, 0, 10.0, 100.0, 3600)
assert abs(sum(v[2] for v in out.values()) - 100.0) < 1e-9 and abs(out["dwm"][2] - 30.0) < 1e-9
assert abs(out["Other"][2] - 10.0) < 1e-9 and "dwm" in out and out["dwm"][1] == 0
print("GPU attribution tests passed")

# Old readings with no per-part columns get them rebuilt, only when they add up to the stored total.
from sampler import repair_parts
con = _connect(":memory:")
good = sum(breakdown(cfg, 50, 20, True).values())
con.execute("INSERT INTO samples (ts, secs, cpu, gpu, screen_on, watts) VALUES ('a', 5, 50, 20, 1, ?)", (good,))
con.execute("INSERT INTO samples (ts, secs, cpu, gpu, screen_on, watts) VALUES ('b', 5, 50, 20, 1, 999)")
assert repair_parts(con, cfg) == 1
parts = con.execute("SELECT cpu_w + gpu_w + base_w + monitor_w + psu_loss_w FROM samples ORDER BY ts").fetchall()
assert abs(parts[0][0] - good) < 1e-9 and parts[1][0] == 0
print("part repair tests passed")

# Parts that use no power (a mouse pad, a wired keyboard) are drawn but never counted.
from power import extra_watts as _xw
_c = {"extra_parts": [{"id": "pad", "name": "Pad", "watts": 9, "when": "none"},
                      {"id": "spk", "name": "Spk", "watts": 8, "when": "pc"}]}
assert _xw(_c, 0, 0, True) == {"x:spk": 8.0}
print("no-power part tests passed")

# Every 3D model, desk shape and leg style draws without error, also with a riser, a shelf and odd sizes.
from scene3d import MODELS, SHAPES, LEGS
from app import THEMES as _THEMES
_r = _tk.Tk()
_r.withdraw()
_cv = _tk.Canvas(_r, width=900, height=420)
_cv.winfo_width = lambda: 900
_cv.winfo_height = lambda: 420
_parts = [{"id": f"m{i}", "name": k, "watts": v[2], "when": v[3], "model": k} for i, (k, v) in enumerate(MODELS.items())]
for shape in SHAPES:
    for legs in LEGS:
        cfg5 = {"extra_parts": _parts, "desk": {"shape": shape, "legs": legs, "riser": True, "shelf": legs == "Frame",
                                                "width": 900 if legs == "Drawers" else 500, "material": "Custom colour"},
                "peripherals": {"keyboard": "60 %", "pad": "Desk-wide", "pad_style": "Plain colour", "kb_rgb": False}}
        sc = Scene(_cv, dict(_THEMES["dark"], mono="Consolas", display="Bahnschrift"), cfg5)
        sc.draw({"cpu": 30, "gpu": 20, "base": 30, "monitor": 25, "psu_loss": 10}, set(), 120, dt=0.016)
        assert sc.k > 0.2, (shape, legs, sc.k)
_r.destroy()
print("3D model and desk tests passed")

# Anomaly detection: the friend's threshold formula, the schedule check, gap-aware windows, crash rows.
import anomaly as _an
_e = np.full(10000, 0.001)
_e[5000] = 0.1
_th = _an.calibrate(_e)
_p = np.percentile(_e, 99.99)
assert abs(_th["point"] - max(_p * 1.5, 0.04)) < 1e-12
assert abs(_th["collective"] - min(max(np.percentile(_an.rolling_mean(_e, 12)[11:], 99.9) * 1.4, 0.012),
                                   0.35 * _th["point"])) < 1e-12
assert abs(_th["penalty"] - min(_th["collective"] * 2, _th["point"] * 0.75)) < 1e-12
# 3 weeks of use 18:00-22:00 at 150 W; 03:00 is off-hours, 900 W at 19:00 is over-power.
_ts = np.array([np.datetime64("2026-11-02T18:00") + np.timedelta64(d, "D") + np.timedelta64(m, "m")
                for d in range(21) for m in range(0, 240, 5)], "datetime64[s]")
_prof = _an.fit_schedule(_ts, np.full(len(_ts), 150.0))
_q = np.array(["2026-11-23T03:00", "2026-11-23T19:00", "2026-11-23T19:05"], "datetime64[s]")
_off, _over, _ = _an.schedule_flags(_q, np.array([100.0, 900.0, 160.0]), _prof)
assert list(_off) == [True, False, False] and list(_over) == [False, True, False]
# A 1-minute gap breaks the window: 30 readings 5 s apart, a gap, 30 more -> 7 + 7 windows of 24.
_t = np.concatenate([np.arange(30) * 5, 400 + np.arange(30) * 5]).astype("datetime64[s]")
_X, _end = _an.windows(np.zeros((60, 2)), _t, max_gap=15)
assert len(_X) == 14 and 29 not in set(_end - 23) and all(_end[_end >= 30] - 23 >= 30)
# A crash is placed at the last reading before the restart, and only once.
con = _connect(":memory:")
con.execute("INSERT INTO samples (ts, secs, cpu, gpu, screen_on, watts) VALUES ('2026-12-16T20:36:17', 5, 1, 1, 1, 90)")
_boot = _dt(2026, 12, 16, 20, 37, 31)
assert _an.save_crashes(con, [_boot]) == 1 and _an.save_crashes(con, [_boot]) == 0
assert con.execute("SELECT ts, kind FROM anomalies").fetchall() == [("2026-12-16T20:36:17", "crash")]
print("anomaly rule tests passed")

# The numpy LSTM used in the app gives the same output as Keras (needs TensorFlow; skipped without it).
try:
    import tensorflow as _tf  # noqa: F401
except ImportError:
    print("numpy vs Keras test skipped: TensorFlow not installed")
else:
    _m = _an.build_model(9)
    _x = np.random.default_rng(1).random((16, _an.STEPS, 9)).astype("float32")
    _diff = np.abs(_m.predict(_x, verbose=0) - _an.reconstruct(_an.export_weights(_m), _x)).max()
    assert _diff < 1e-5, _diff
    print(f"numpy vs Keras test passed (max diff {_diff:.1e})")

# Startup race: the UI, sampler and worker open the database at once; a column one of them just added
# must not crash the others (a dead worker left the whole dashboard at 0 on 18 Dec 2026).
import os as _os, tempfile as _tf2, threading as _th
_db = _os.path.join(_tf2.mkdtemp(), "race.db")
_c = _sqlite3.connect(_db)
_c.execute("CREATE TABLE app_usage (ts TEXT NOT NULL, app TEXT NOT NULL, fg_secs REAL NOT NULL, cpu_wh REAL NOT NULL, gpu_wh REAL NOT NULL)")
_c.commit(); _c.close()
_errs, _go = [], _th.Barrier(8)
def _open():
    _go.wait()
    try:
        _connect(_db)
    except Exception as e:
        _errs.append(e)
_ts = [_th.Thread(target=_open) for _ in range(8)]
[t.start() for t in _ts]; [t.join() for t in _ts]
assert not _errs, _errs
print("database upgrade race tests passed")

# Hourly app totals: filled from old rows, kept in step by the trigger, and equal to the raw rows.
from sampler import app_daily, app_totals, connect as _connect, screen_time
_db2 = _os.path.join(_tf2.mkdtemp(), "hours.db")
_c = _connect(_db2)
_c.execute("DROP TRIGGER app_hours_add"); _c.execute("DROP TABLE app_hours")  # a database from before this table
_add = "INSERT INTO app_usage (ts, app, fg_secs, cpu_wh, gpu_wh, open_secs) VALUES (?, ?, ?, ?, ?, ?)"
_c.executemany(_add, [("2026-12-01T09:59:55", "a", 5, 1, 0, 5), ("2026-12-01T10:00:00", "a", 5, 1, 2, 5),
                      ("2026-12-02T00:00:00", "b", 5, 0, 0, 5)])
_c.commit(); _c.close()
_c = _connect(_db2)
_c.execute(_add, ("2026-12-01T10:30:00", "a", 5, 0, 0, 10)); _c.commit()
_d1, _d2 = "2026-12-01T00:00:00", "2026-12-02T00:00:00"
assert [(r[0], r[3], r[4], r[5]) for r in app_totals(_c, _d1, _d2)] == [("a", 15, 0.004, 20)]
assert screen_time(_c, _d1, _d2, 13) == {"2026-12-01T09": 5, "2026-12-01T10": 10}
assert app_daily(_c, "a", "2026-12-01", "2026-12-02") == {"2026-12-01": (15, 0.004)}
assert app_totals(_c, "2026-12-01T10:15:00", _d2)[0][3] == 5  # a cycle starting off the hour stays exact
_c.close()
print("hourly app totals tests passed")

# A first start has no config.json: the built-in defaults must cover every setting the code reads directly.
import re as _re
from pathlib import Path as _Path
from app import DEFAULTS
_used = {k for f in _Path(__file__).parent.glob("*.py") for k in _re.findall(r'(?<!\w)(?:self\.)?cfg\["(\w+)"\]', f.read_text(encoding="utf-8"))}
assert _used - {"layout"} <= set(DEFAULTS), _used - set(DEFAULTS)
print("first start defaults tests passed")
