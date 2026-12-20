"""Independent recheck of every calculation against real readings.

Usage (with the app closed, or on a copy of usage.db):
    python verify_calcs.py . "NeoN PC Monitor/usage.db" "NeoN PC Monitor/config.json"
"""
import json, sqlite3, sys
from datetime import datetime, timedelta
sys.path.insert(0, sys.argv[1])
import power, sampler
from worker import SessionTracker
con = sqlite3.connect(sys.argv[2]); cfg = json.load(open(sys.argv[3]))
rows = con.execute("SELECT ts,secs,cpu,gpu,screen_on,watts,cpu_w,gpu_w,base_w,monitor_w,psu_loss_w,extra FROM samples ORDER BY ts").fetchall()
print(f"{len(rows)} readings, {rows[0][0]} .. {rows[-1][0]}")
bad = {"sum": 0, "cpu": 0, "gpu": 0, "base": 0, "mon": 0, "psu": 0}
for ts, secs, cpu, gpu, scr, W, cw, gw, bw, mw, pw, ex in rows:
    extra = sum(json.loads(ex).values()) if ex else 0
    if abs(W - (cw + gw + bw + mw + pw + extra)) > 1e-6: bad["sum"] += 1
    # by hand, not via power.py
    if abs(cw - (cfg["cpu_idle_w"] + min(max(cpu, 0), 100) / 100 * (cfg["cpu_max_w"] - cfg["cpu_idle_w"]))) > 1e-6: bad["cpu"] += 1
    if abs(gw - (cfg["gpu_idle_w"] + min(max(gpu, 0), 100) / 100 * (cfg["gpu_max_w"] - cfg["gpu_idle_w"]))) > 1e-6: bad["gpu"] += 1
    if abs(bw - cfg["other_w"]) > 1e-9: bad["base"] += 1
    if abs(mw - (cfg["monitor_w"] if scr else 0)) > 1e-9: bad["mon"] += 1
    dc = cw + gw + bw
    if abs(pw - (dc / cfg["psu_efficiency"] - dc)) > 1e-6: bad["psu"] += 1
print("per-reading mismatches:", bad)
sec_max = max(r[1] for r in rows); print(f"largest secs {sec_max:.2f} (cap {3*cfg['sample_seconds']})")

# totals() vs a plain Python sum, for the current cycle and for today
th = cfg["heavy_threshold"]
start, end = power.cycle_bounds(cfg["cycle_day"], cfg["cycle_time"], datetime.now())
print("cycle", start, "->", end)
sel = [r for r in rows if start.isoformat() <= r[0] < end.isoformat()]
kwh = sum(r[5] * r[1] for r in sel) / 3.6e6
up = sum(r[1] for r in sel); scr = sum(r[1] for r in sel if r[4]); heavy = sum(r[1] for r in sel if max(r[2], r[3]) >= th)
hk = sum(r[5] * r[1] for r in sel if max(r[2], r[3]) >= th) / 3.6e6
t = sampler.totals(con, th, start.isoformat(), end.isoformat())[0]
for name, a, b in (("kWh", kwh, t[4]), ("uptime s", up, t[1]), ("screen s", scr, t[2]), ("heavy s", heavy, t[3]), ("heavy kWh", hk, t[10])):
    print(f"  {name:10s} python {a:12.6f}  sql {b:12.6f}  {'OK' if abs(a-b) < 1e-6 else 'MISMATCH'}")
parts = [sum(r[6 + i] * r[1] for r in sel) / 3.6e6 for i in range(5)]
print("  parts sum = kWh:", "OK" if abs(sum(parts) - kwh) < 1e-9 else f"MISMATCH {sum(parts)} vs {kwh}")
print(f"  cost {kwh:.4f} kWh x {cfg['rate_per_kwh']} = {kwh*cfg['rate_per_kwh']:.2f}; app shows {power.cost(t[4], cfg['rate_per_kwh']):.2f}")

# sessions: recompute by hand with a 300 s gap
sess, prev = [], None
for r in rows:
    t0 = datetime.fromisoformat(r[0])
    if prev is None or (t0 - prev).total_seconds() > 300: sess.append([t0 - timedelta(seconds=r[1]), t0, 0.0, 0.0])
    sess[-1][1] = t0; sess[-1][2] += r[1]; sess[-1][3] += r[5] * r[1] / 3.6e6; prev = t0
app_s = sampler.sessions(con, "0", "9999", th)
ok = len(sess) == len(app_s) and all(abs(a[2] - b["secs"]) < 1e-6 and abs(a[3] - b["kwh"]) < 1e-9 for a, b in zip(sess, app_s))
print(f"sessions: {len(sess)} by hand, {len(app_s)} by app ->", "OK" if ok else "MISMATCH")
cur = SessionTracker().update(con, th)
print("current session tracker vs last full session:", "OK" if (cur is None or abs(cur["kwh"] - app_s[-1]["kwh"]) < 1e-9) else "MISMATCH")
starts = sum(sampler.session_starts(con, "0", "9999").values())
print("session_starts (SQL) count:", starts, "OK" if starts == len(sess) else "MISMATCH")

# per-app energy: CPU+GPU Wh above idle should equal the app_usage sum, per reading
dyn = {r[0]: (max(r[6] - cfg["cpu_idle_w"], 0) + max(r[7] - cfg["gpu_idle_w"], 0)) * r[1] / 3600 for r in rows}
app = dict(con.execute("SELECT ts, SUM(cpu_wh+gpu_wh) FROM app_usage GROUP BY ts"))
common = [k for k in app if k in dyn]
cpu_only = {r[0]: max(r[6] - cfg["cpu_idle_w"], 0) * r[1] / 3600 for r in rows}
appc = dict(con.execute("SELECT ts, SUM(cpu_wh) FROM app_usage GROUP BY ts"))
errc = max(abs(appc[k] - cpu_only[k]) for k in common)
appg = dict(con.execute("SELECT ts, SUM(gpu_wh) FROM app_usage GROUP BY ts"))
gpu_only = {r[0]: max(r[7] - cfg["gpu_idle_w"], 0) * r[1] / 3600 for r in rows}
errg = [abs(appg[k] - gpu_only[k]) for k in common]
print(f"per-app CPU Wh vs CPU above idle: max error {errc:.2e} Wh over {len(common)} readings")
print(f"per-app GPU Wh vs GPU above idle: max error {max(errg):.4f} Wh, readings off by >1%: {sum(e > 0.01*max(gpu_only[k],1e-9) for e,k in zip(errg,common))}")
fg = dict(con.execute("SELECT ts, SUM(fg_secs) FROM app_usage GROUP BY ts"))
over = sum(1 for k in common if fg[k] > dict((r[0], r[1]) for r in rows)[k] + 1e-6)
print("screen time never exceeds the reading's seconds:", "OK" if over == 0 else f"{over} readings over")

# billing cycle edge cases
cb = power.cycle_bounds
assert cb(31, "00:00", datetime(2027, 2, 10)) == (datetime(2027, 1, 31), datetime(2027, 2, 28))
assert cb(31, "00:00", datetime(2028, 2, 29, 12)) == (datetime(2028, 2, 29), datetime(2028, 3, 31))
assert cb(15, "08:00", datetime(2026, 12, 15, 7, 59)) == (datetime(2026, 11, 15, 8), datetime(2026, 12, 15, 8))
assert cb(1, "00:00", datetime(2027, 1, 1)) == (datetime(2027, 1, 1), datetime(2027, 2, 1))
print("billing cycle edge cases: OK")
